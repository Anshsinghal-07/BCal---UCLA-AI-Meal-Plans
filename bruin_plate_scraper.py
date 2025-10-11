
"""
bruin_plate_scraper.py
----------------------
Scrapes menu items from UCLA's Bruin Plate Dining page and writes nutrition data to CSV
using the same schema as your de_neve_menu.csv:
    ['Meal','Category','Food Item','Calories (kcal)','Total Fat (g)','Saturated Fat (g)','Trans Fat (g)','Cholesterol (mg)','Sodium (mg)','Total Carbohydrate (g)','Dietary Fiber (g)','Sugars (g)','Added Sugars (g)','Protein (g)','Calcium (mg)','Iron (mg)','Potassium (mg)','Vitamin A (mcg)','Vitamin B6 (mg)','Vitamin B12 (mcg)','Vitamin C (mg)','Vitamin D (mcg)']

Usage:
    python bruin_plate_scraper.py --out bruin_plate_menu.csv [--date YYYY-MM-DD]

Notes:
- If --date is omitted, the scraper fetches the default page (usually "today").
- The page typically exposes item-level "See Meal Details" links opening a menu-item page.
  The script follows those links to parse numeric nutrition values.
- Built to be resilient to small HTML changes by relying on headings proximity rather than rigid CSS.
- Includes a small delay between requests to be polite.

Dependencies:
    pip install requests beautifulsoup4 lxml
"""

import argparse
import csv
import re
import sys
import time
from dataclasses import dataclass
from typing import List, Optional, Tuple
from urllib.parse import urljoin, urlencode

import requests
from bs4 import BeautifulSoup, Tag

BASE_URL = "https://dining.ucla.edu/bruin-plate/"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/118.0 Safari/537.36"
}

MEAL_NAMES = ("Breakfast", "Brunch", "Lunch", "Dinner", "Late Night")

class MenuRecord:
    __slots__ = ("Meal","Category","Food_Item","Calories_kcal","Total_Fat_g","Saturated_Fat_g","Trans_Fat_g","Cholesterol_mg","Sodium_mg","Total_Carbohydrate_g","Dietary_Fiber_g","Sugars_g","Added_Sugars_g","Protein_g","Calcium_mg","Iron_mg","Potassium_mg","Vitamin_A_mcg","Vitamin_B6_mg","Vitamin_B12_mcg","Vitamin_C_mg","Vitamin_D_mcg")
    def __init__(self, Meal: str, Category: str, Food_Item: str,
                 Calories_kcal: Optional[float], Total_Fat_g: Optional[float],
                 Saturated_Fat_g: Optional[float], Trans_Fat_g: Optional[float],
                 Cholesterol_mg: Optional[float], Sodium_mg: Optional[float],
                 Total_Carbohydrate_g: Optional[float], Dietary_Fiber_g: Optional[float],
                 Sugars_g: Optional[float], Added_Sugars_g: Optional[float],
                 Protein_g: Optional[float], Calcium_mg: Optional[float],
                 Iron_mg: Optional[float], Potassium_mg: Optional[float],
                 Vitamin_A_mcg: Optional[float], Vitamin_B6_mg: Optional[float],
                 Vitamin_B12_mcg: Optional[float], Vitamin_C_mg: Optional[float],
                 Vitamin_D_mcg: Optional[float]):
        self.Meal = Meal
        self.Category = Category
        self.Food_Item = Food_Item
        self.Calories_kcal = Calories_kcal
        self.Total_Fat_g = Total_Fat_g
        self.Saturated_Fat_g = Saturated_Fat_g
        self.Trans_Fat_g = Trans_Fat_g
        self.Cholesterol_mg = Cholesterol_mg
        self.Sodium_mg = Sodium_mg
        self.Total_Carbohydrate_g = Total_Carbohydrate_g
        self.Dietary_Fiber_g = Dietary_Fiber_g
        self.Sugars_g = Sugars_g
        self.Added_Sugars_g = Added_Sugars_g
        self.Protein_g = Protein_g
        self.Calcium_mg = Calcium_mg
        self.Iron_mg = Iron_mg
        self.Potassium_mg = Potassium_mg
        self.Vitamin_A_mcg = Vitamin_A_mcg
        self.Vitamin_B6_mg = Vitamin_B6_mg
        self.Vitamin_B12_mcg = Vitamin_B12_mcg
        self.Vitamin_C_mg = Vitamin_C_mg
        self.Vitamin_D_mcg = Vitamin_D_mcg

    def to_csv_row(self):
        return {
            "Meal": self.Meal,
            "Category": self.Category,
            "Food Item": self.Food_Item,
            "Calories (kcal)": self.Calories_kcal,
            "Total Fat (g)": self.Total_Fat_g,
            "Saturated Fat (g)": self.Saturated_Fat_g,
            "Trans Fat (g)": self.Trans_Fat_g,
            "Cholesterol (mg)": self.Cholesterol_mg,
            "Sodium (mg)": self.Sodium_mg,
            "Total Carbohydrate (g)": self.Total_Carbohydrate_g,
            "Dietary Fiber (g)": self.Dietary_Fiber_g,
            "Sugars (g)": self.Sugars_g,
            "Added Sugars (g)": self.Added_Sugars_g,
            "Protein (g)": self.Protein_g,
            "Calcium (mg)": self.Calcium_mg,
            "Iron (mg)": self.Iron_mg,
            "Potassium (mg)": self.Potassium_mg,
            "Vitamin A (mcg)": self.Vitamin_A_mcg,
            "Vitamin B6 (mg)": self.Vitamin_B6_mg,
            "Vitamin B12 (mcg)": self.Vitamin_B12_mcg,
            "Vitamin C (mg)": self.Vitamin_C_mg,
            "Vitamin D (mcg)": self.Vitamin_D_mcg,
        }

def fetch_html(url: str, params: Optional[dict] = None) -> BeautifulSoup:
    if params:
        url = f"{url}?{urlencode(params)}"
    resp = requests.get(url, headers=HEADERS, timeout=20)
    resp.raise_for_status()
    return BeautifulSoup(resp.text, "lxml")

def nearest_heading_text(node: Tag, tag_names: Tuple[str, ...]) -> Optional[str]:
    cur = node
    while cur:
        cur = cur.find_previous()
        if isinstance(cur, Tag) and cur.name in tag_names:
            return cur.get_text(strip=True)
    return None

def nearest_meal(node: Tag) -> Optional[str]:
    """Find the nearest preceding heading that looks like a meal name."""
    cur = node
    while cur:
        cur = cur.find_previous()
        if isinstance(cur, Tag):
            if cur.name in ("h1","h2","h3","h4","h5"):
                txt = cur.get_text(" ", strip=True)
                for meal in MEAL_NAMES:
                    if meal.lower() in txt.lower():
                        return meal
    return None

def extract_item_links(soup: BeautifulSoup) -> List[Tuple[str, str, str, str]]:
    """
    Return list of tuples: (meal, station/category, item_name, item_detail_url)
    Finds 'See Meal Details' anchors, then pulls the nearest preceding item (h3) and station (h2),
    and meal heading (h1/h2) above them.
    """
    results = []
    for a in soup.find_all('a'):
        if a.get("href") and a.get_text(strip=True).lower() == "see meal details":
            item_name = nearest_heading_text(a, ("h3",)) or ""
            station = nearest_heading_text(a, ("h2",)) or ""
            meal = nearest_meal(a) or ""
            href = urljoin(BASE_URL, a["href"])
            if item_name and station:
                results.append((meal, station, item_name, href))
    # Deduplicate
    deduped = []
    seen = set()
    for tup in results:
        if tup not in seen:
            seen.add(tup)
            deduped.append(tup)
    return deduped

# Extended nutrition regex patterns
CAL_RE = re.compile(r"Calories\s+([0-9]+(?:\.[0-9]+)?)\b", re.I)
TFAT_RE = re.compile(r"Total\s+Fat\s+([0-9]+(?:\.[0-9]+)?)\s*g", re.I)
SFAT_RE = re.compile(r"Saturated\s+Fat\s+([0-9]+(?:\.[0-9]+)?)\s*g", re.I)
TFAT2_RE = re.compile(r"Trans\s+Fat\s+([0-9]+(?:\.[0-9]+)?)\s*g", re.I)
CHOL_RE = re.compile(r"Cholesterol\s+([0-9]+(?:\.[0-9]+)?)\s*mg", re.I)
SOD_RE = re.compile(r"Sodium\s+([0-9]+(?:\.[0-9]+)?)\s*mg", re.I)
TCARB_RE = re.compile(r"Total\s+Carbohydrate\s+([0-9]+(?:\.[0-9]+)?)\s*g", re.I)
DFIB_RE = re.compile(r"Dietary\s+Fiber\s+([0-9]+(?:\.[0-9]+)?)\s*g", re.I)
SUG_RE = re.compile(r"Sugars\s+([0-9]+(?:\.[0-9]+)?)\s*g", re.I)
ASUG_RE = re.compile(r"Added\s+Sugars\s+([0-9]+(?:\.[0-9]+)?)\s*g", re.I)
PROT_RE = re.compile(r"Protein\s+([0-9]+(?:\.[0-9]+)?)\s*g", re.I)
CALC_RE = re.compile(r"Calcium\s+([0-9]+(?:\.[0-9]+)?)\s*mg", re.I)
FE_RE = re.compile(r"Iron\s+([0-9]+(?:\.[0-9]+)?)\s*mg", re.I)
K_RE = re.compile(r"Potassium\s+([0-9]+(?:\.[0-9]+)?)\s*mg", re.I)
VA_RE = re.compile(r"Vitamin\s+A\s+([0-9]+(?:\.[0-9]+)?)\s*µg", re.I)
VB6_RE = re.compile(r"Vitamin\s+B6\s+([0-9]+(?:\.[0-9]+)?)\s*mg", re.I)
VB12_RE = re.compile(r"Vitamin\s+B12\s+([0-9]+(?:\.[0-9]+)?)\s*µg", re.I)
VC_RE = re.compile(r"Vitamin\s+C\s+([0-9]+(?:\.[0-9]+)?)\s*mg", re.I)
VD_RE = re.compile(r"Vitamin\s+D\s+([0-9]+(?:\.[0-9]+)?)\s*µg", re.I)

def parse_nutrition_from_menu_item(url: str):
    soup = fetch_html(url)
    text = soup.get_text("\n", strip=True)

    def grab(pattern):
        m = pattern.search(text)
        if m:
            try:
                return float(m.group(1))
            except ValueError:
                return None
        return None

    return (
        grab(CAL_RE),      # Calories
        grab(TFAT_RE),     # Total Fat
        grab(SFAT_RE),     # Saturated Fat
        grab(TFAT2_RE),    # Trans Fat
        grab(CHOL_RE),     # Cholesterol
        grab(SOD_RE),      # Sodium
        grab(TCARB_RE),    # Total Carbohydrate
        grab(DFIB_RE),     # Dietary Fiber
        grab(SUG_RE),      # Sugars
        grab(ASUG_RE),     # Added Sugars
        grab(PROT_RE),     # Protein
        grab(CALC_RE),     # Calcium
        grab(FE_RE),       # Iron
        grab(K_RE),        # Potassium
        grab(VA_RE),       # Vitamin A
        grab(VB6_RE),      # Vitamin B6
        grab(VB12_RE),     # Vitamin B12
        grab(VC_RE),       # Vitamin C
        grab(VD_RE),       # Vitamin D
    )

def scrape(date_str: Optional[str] = None, delay: float = 0.5) -> List[MenuRecord]:
    params = {"date": date_str} if date_str else None
    soup = fetch_html(BASE_URL, params=params)
    items = extract_item_links(soup)

    records: List[MenuRecord] = []
    for meal, station, item_name, href in items:
        try:
            (calories, fat_g, sat_fat_g, trans_fat_g, chol_mg, sod_mg,
             carb_g, fiber_g, sugars_g, added_sugars_g, protein_g,
             calc_mg, iron_mg, pot_mg, va_mcg, vb6_mg, vb12_mcg, vc_mg, vd_mcg) = parse_nutrition_from_menu_item(href)
        except Exception:
            calories = fat_g = sat_fat_g = trans_fat_g = chol_mg = sod_mg = None
            carb_g = fiber_g = sugars_g = added_sugars_g = protein_g = None
            calc_mg = iron_mg = pot_mg = va_mcg = vb6_mg = vb12_mcg = vc_mg = vd_mcg = None
        records.append(MenuRecord(
            Meal=meal or "",
            Category=station,
            Food_Item=item_name,
            Calories_kcal=calories,
            Total_Fat_g=fat_g,
            Saturated_Fat_g=sat_fat_g,
            Trans_Fat_g=trans_fat_g,
            Cholesterol_mg=chol_mg,
            Sodium_mg=sod_mg,
            Total_Carbohydrate_g=carb_g,
            Dietary_Fiber_g=fiber_g,
            Sugars_g=sugars_g,
            Added_Sugars_g=added_sugars_g,
            Protein_g=protein_g,
            Calcium_mg=calc_mg,
            Iron_mg=iron_mg,
            Potassium_mg=pot_mg,
            Vitamin_A_mcg=va_mcg,
            Vitamin_B6_mg=vb6_mg,
            Vitamin_B12_mcg=vb12_mcg,
            Vitamin_C_mg=vc_mg,
            Vitamin_D_mcg=vd_mcg,
        ))
        time.sleep(delay)
    return records

def write_csv(records: List[MenuRecord], out_path: str):
    fieldnames = ["Meal","Category","Food Item","Calories (kcal)","Total Fat (g)","Saturated Fat (g)","Trans Fat (g)","Cholesterol (mg)","Sodium (mg)","Total Carbohydrate (g)","Dietary Fiber (g)","Sugars (g)","Added Sugars (g)","Protein (g)","Calcium (mg)","Iron (mg)","Potassium (mg)","Vitamin A (mcg)","Vitamin B6 (mg)","Vitamin B12 (mcg)","Vitamin C (mg)","Vitamin D (mcg)"]
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in records:
            writer.writerow(r.to_csv_row())

def main():
    parser = argparse.ArgumentParser(description="Scrape Bruin Plate nutrition to CSV")
    parser.add_argument("--out", required=True, help="Output CSV path")
    parser.add_argument("--date", help="Optional date YYYY-MM-DD")
    parser.add_argument("--delay", type=float, default=0.5, help="Delay between requests (seconds)")
    args = parser.parse_args()

    try:
        records = scrape(date_str=args.date, delay=args.delay)
    except requests.HTTPError as e:
        print(f"HTTP error fetching main page: {e}", file=sys.stderr)
        sys.exit(2)
    except Exception as e:
        print(f"Unexpected error: {e}", file=sys.stderr)
        sys.exit(3)

    write_csv(records, args.out)
    print(f"Wrote {len(records)} rows to {args.out}")

if __name__ == "__main__":
    main()
