
"""
de_neve_scraper.py
-------------------
Scrapes menu items from UCLA's De Neve Dining page and writes nutrition data to CSV
in the same column format as the provided sample dataset:
    ['Meal','Category','Food Item','Calories (kcal)','Total Fat (g)','Protein (g)','Potassium (mg)','Iron (mg)']

Usage:
    python de_neve_scraper.py --out de_neve_menu.csv [--date YYYY-MM-DD]

Notes:
- If --date is omitted, the scraper fetches the default page (usually "today").
- The page supports a "Calculate Nutrition" per item which opens a recipe page, e.g.:
      https://dining.ucla.edu/menu-item/?recipe=142
  We follow these links to extract the numeric nutrition values.
- Be gentle: includes a small delay between requests.

Dependencies:
    pip install requests beautifulsoup4 lxml

Tested against the structure visible on 2025-10-06.
"""

import argparse
import csv
import re
import sys
import time
from dataclasses import dataclass, asdict
from typing import List, Optional, Tuple
from urllib.parse import urljoin, urlencode

import requests
from bs4 import BeautifulSoup, Tag

BASE_URL = "https://dining.ucla.edu/de-neve-dining/"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/118.0 Safari/537.36"
}

@dataclass
class MenuRecord:
    Meal: str
    Category: str
    Food_Item: str
    Calories_kcal: Optional[float]
    Total_Fat_g: Optional[float]
    Saturated_Fat_g: Optional[float]
    Trans_Fat_g: Optional[float]
    Cholesterol_mg: Optional[float]
    Sodium_mg: Optional[float]
    Total_Carbohydrate_g: Optional[float]
    Dietary_Fiber_g: Optional[float]
    Sugars_g: Optional[float]
    Added_Sugars_g: Optional[float]
    Protein_g: Optional[float]
    Calcium_mg: Optional[float]
    Iron_mg: Optional[float]
    Potassium_mg: Optional[float]
    Vitamin_A_mcg: Optional[float]
    Vitamin_B6_mg: Optional[float]
    Vitamin_B12_mcg: Optional[float]
    Vitamin_C_mg: Optional[float]
    Vitamin_D_mcg: Optional[float]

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
        # Some UCLA dining pages accept a date query param, but if not, the server ignores it safely.
        url = f"{url}?{urlencode(params)}"
    resp = requests.get(url, headers=HEADERS, timeout=20)
    resp.raise_for_status()
    return BeautifulSoup(resp.text, "lxml")

def nearest_heading_text(node: Tag, tag_names: Tuple[str, ...]) -> Optional[str]:
    """Walk backwards to find nearest preceding heading matching tag_names."""
    cur = node
    while cur:
        cur = cur.find_previous()
        if isinstance(cur, Tag) and cur.name in tag_names:
            # Strip leading '#' etc. if present; but in rendered HTML they are normal headings (h2/h3/h1).
            return cur.get_text(strip=True)
    return None

def nearest_meal(node: Tag) -> str:
    """Find the nearest preceding meal section name: Breakfast, Lunch, or Dinner."""
    cur = node
    while cur:
        cur = cur.find_previous()
        if isinstance(cur, Tag) and cur.name in ("h1","h2","h3"):
            txt = cur.get_text(strip=True).lower()
            if "breakfast" in txt:
                return "Breakfast"
            if "lunch" in txt:
                return "Lunch"
            if "dinner" in txt:
                return "Dinner"
    return ""

def extract_item_links(soup: BeautifulSoup) -> List[Tuple[str, str, str, str]]:
    """
    Return list of tuples: (meal, station/category, item_name, item_detail_url)
    Finds 'See Meal Details' anchors, then pulls the nearest preceding h3 (item) and h2 (station).
    """
    results = []
    # Anchor text appears as 'See Meal Details'
    for a in soup.find_all('a'):
        if a.get_text(strip=True).lower() == "see meal details" and a.get("href"):
            meal = nearest_meal(a) or ""
            item_name = nearest_heading_text(a, ("h3",)) or ""
            station = nearest_heading_text(a, ("h2",)) or ""
            href = urljoin(BASE_URL, a["href"])
            if item_name and station:
                results.append((meal, station, item_name, href))
    # Deduplicate while preserving order
    seen = set()
    deduped = []
    for tup in results:
        if tup not in seen:
            seen.add(tup)
            deduped.append(tup)
    return deduped

# Regex patterns for all nutrition values
CAL_RE = re.compile(r"Calories\s+([0-9]+(?:\.[0-9]+)?)\b", re.I)
TFAT_RE = re.compile(r"Total\s+Fat\s*([0-9]+(?:\.[0-9]+)?)\s*g", re.I)
SFAT_RE = re.compile(r"Saturated\s+Fat\s*([0-9]+(?:\.[0-9]+)?)\s*g", re.I)
TRANS_RE = re.compile(r"Trans\s+Fat\s*([0-9]+(?:\.[0-9]+)?)\s*g", re.I)
CHOL_RE = re.compile(r"Cholesterol\s*([0-9]+(?:\.[0-9]+)?)\s*mg", re.I)
SOD_RE = re.compile(r"Sodium\s*([0-9]+(?:\.[0-9]+)?)\s*mg", re.I)
TCARB_RE = re.compile(r"Total\s+Carbohydrate\s*([0-9]+(?:\.[0-9]+)?)\s*g", re.I)
FIBER_RE = re.compile(r"Dietary\s+Fiber\s*([0-9]+(?:\.[0-9]+)?)\s*g", re.I)
SUGAR_RE = re.compile(r"(?<!Added\s)Sugars\s*([0-9]+(?:\.[0-9]+)?)\s*g", re.I)
ADD_SUGAR_RE = re.compile(r"(?:Includes\s+)?Added\s+Sugars\s*([0-9]+(?:\.[0-9]+)?)\s*g", re.I)
PROT_RE = re.compile(r"Protein\s*([0-9]+(?:\.[0-9]+)?)\s*g", re.I)
CALC_RE = re.compile(r"Calcium\s*([0-9]+(?:\.[0-9]+)?)\s*mg", re.I)
FE_RE = re.compile(r"Iron\s*([0-9]+(?:\.[0-9]+)?)\s*mg", re.I)
K_RE = re.compile(r"Potassium\s*([0-9]+(?:\.[0-9]+)?)\s*mg", re.I)
VITA_RE = re.compile(r"Vitamin\s+A\s*([0-9]+(?:\.[0-9]+)?)\s*(?:µg|mcg)", re.I)
VITB6_RE = re.compile(r"Vitamin\s+B6\s*([0-9]+(?:\.[0-9]+)?)\s*mg", re.I)
VITB12_RE = re.compile(r"Vitamin\s+B12\s*([0-9]+(?:\.[0-9]+)?)\s*(?:µg|mcg)", re.I)
VITC_RE = re.compile(r"Vitamin\s+C\s*([0-9]+(?:\.[0-9]+)?)\s*mg", re.I)
VITD_RE = re.compile(r"Vitamin\s+D\s*([0-9]+(?:\.[0-9]+)?)\s*(?:µg|mcg)", re.I)

def parse_nutrition_from_menu_item(url: str) -> Tuple[Optional[float], ...]:
    """
    Returns all nutrition values from a menu-item page.
    """
    soup = fetch_html(url)
    text = soup.get_text("\n", strip=True)

    def grab(pattern: re.Pattern) -> Optional[float]:
        m = pattern.search(text)
        if m:
            try:
                return float(m.group(1))
            except ValueError:
                return None
        return None

    return (
        grab(CAL_RE), grab(TFAT_RE), grab(SFAT_RE), grab(TRANS_RE), grab(CHOL_RE),
        grab(SOD_RE), grab(TCARB_RE), grab(FIBER_RE), grab(SUGAR_RE), grab(ADD_SUGAR_RE),
        grab(PROT_RE), grab(CALC_RE), grab(FE_RE), grab(K_RE), grab(VITA_RE),
        grab(VITB6_RE), grab(VITB12_RE), grab(VITC_RE), grab(VITD_RE)
    )

def scrape(date_str: Optional[str] = None, delay: float = 0.5) -> List[MenuRecord]:
    params = {"date": date_str} if date_str else None
    soup = fetch_html(BASE_URL, params=params)
    items = extract_item_links(soup)

    records: List[MenuRecord] = []
    for meal, station, item_name, href in items:
        try:
            nutrition = parse_nutrition_from_menu_item(href)
        except Exception as e:
            nutrition = tuple([None] * 19)
        records.append(MenuRecord(
            Meal=meal or "",
            Category=station,
            Food_Item=item_name,
            Calories_kcal=nutrition[0],
            Total_Fat_g=nutrition[1],
            Saturated_Fat_g=nutrition[2],
            Trans_Fat_g=nutrition[3],
            Cholesterol_mg=nutrition[4],
            Sodium_mg=nutrition[5],
            Total_Carbohydrate_g=nutrition[6],
            Dietary_Fiber_g=nutrition[7],
            Sugars_g=nutrition[8],
            Added_Sugars_g=nutrition[9],
            Protein_g=nutrition[10],
            Calcium_mg=nutrition[11],
            Iron_mg=nutrition[12],
            Potassium_mg=nutrition[13],
            Vitamin_A_mcg=nutrition[14],
            Vitamin_B6_mg=nutrition[15],
            Vitamin_B12_mcg=nutrition[16],
            Vitamin_C_mg=nutrition[17],
            Vitamin_D_mcg=nutrition[18]
        ))
        time.sleep(delay)
    return records

def write_csv(records: List[MenuRecord], out_path: str):
    fieldnames = [
        "Meal", "Category", "Food Item", "Calories (kcal)", "Total Fat (g)", "Saturated Fat (g)",
        "Trans Fat (g)", "Cholesterol (mg)", "Sodium (mg)", "Total Carbohydrate (g)",
        "Dietary Fiber (g)", "Sugars (g)", "Added Sugars (g)", "Protein (g)", "Calcium (mg)",
        "Iron (mg)", "Potassium (mg)", "Vitamin A (mcg)", "Vitamin B6 (mg)", "Vitamin B12 (mcg)",
        "Vitamin C (mg)", "Vitamin D (mcg)"
    ]
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        order = {"Breakfast": 0, "Lunch": 1, "Dinner": 2}
        for r in sorted(records, key=lambda x: (order.get(x.Meal or "", 99), x.Category, x.Food_Item)):
            writer.writerow(r.to_csv_row())

def main():
    parser = argparse.ArgumentParser(description="Scrape De Neve Dining nutrition to CSV")
    parser.add_argument("--out", required=True, help="Output CSV path")
    parser.add_argument("--date", help="Optional date YYYY-MM-DD (if site supports)")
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
