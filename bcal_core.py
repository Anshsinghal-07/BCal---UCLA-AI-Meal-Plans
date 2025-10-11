# bcal_core.py
"""
BCal Core — Backend-only meal planning & calorie logic for UCLA students

This module provides pure-Python utilities and data structures:
- Food dataclass & starter in-memory catalog (swap with real data source later)
- TDEE estimation (Mifflin–St Jeor + activity factor)
- Macro target calculation with common splits
- Food filtering (by dining hall & diet tags)
- Simple greedy meal plan builder (demo-quality)
- Plan summarization (calories, macros)
- Lightweight rule-based assistant reply generator

No web server, no HTML/JS. Import these functions/classes into any API, CLI, or agent.

Example:
    from bcal_core import (
        Food, CATALOG, tdee_estimate, macro_targets,
        filter_foods, build_plan, summarize_plan, assistant_reply
    )

    # Estimate maintenance and macros
    tdee = tdee_estimate(weight_lbs=170, height_in=70, age=20, sex="male", activity="moderate")
    p,c,f = macro_targets(calories=int(tdee)-300, style="balanced")

    # Filter foods then build a plan
    foods = filter_foods(CATALOG, dining=["BruinPlate","Rendezvous"], diet=["vegetarian"])
    plan = build_plan(foods, calories_target=int(tdee)-300)
    summary = summarize_plan(plan)

Data notes:
- The starter CATALOG contains demo items with UCLA dining hall tags. Replace/extend with real menus later.
"""

from __future__ import annotations
from dataclasses import dataclass, asdict
from typing import List, Dict, Tuple, Iterable, Optional
import math
import random

# -----------------------------
# Data model
# -----------------------------
@dataclass(frozen=True)
class Food:
    name: str
    calories: int
    protein: float  # grams
    carbs: float    # grams
    fat: float      # grams
    potassium: float  # mg
    iron: float      # mg
    tags: tuple     # e.g., ("vegetarian","dining:BruinPlate")

    def to_dict(self) -> Dict:
        return asdict(self)

# Load UCLA dining data from CSV
import csv
import os

def load_ucla_catalog() -> List[Food]:
    catalog = []
    base_dir = os.path.dirname(__file__)
    # Load from multiple dining hall CSVs
    csv_files = [
        "de_neve_menu.csv",
        "bruin_plate_menu.csv", 
        "rendezvous_menu.csv",
        "bcafe_menu.csv"
    ]
    
    loaded_any = False
    for csv_file in csv_files:
        csv_path = os.path.join(base_dir, csv_file)
        if not os.path.exists(csv_path):
            continue
        loaded_any = True
        try:
            with open(csv_path, 'r', encoding='utf-8') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    if row.get('Calories (kcal)') and str(row['Calories (kcal)']).strip():
                        calories = int(float(row['Calories (kcal)']))
                        protein = float(row['Protein (g)']) if row.get('Protein (g)') else 0
                        fat = float(row['Total Fat (g)']) if row.get('Total Fat (g)') else 0
                        carbs = max(0, (calories - protein*4 - fat*9) / 4)
                        
                        # Determine dining hall from filename
                        if 'bruin_plate' in csv_file:
                            dining_hall = 'BruinPlate'
                        elif 'de_neve' in csv_file:
                            dining_hall = 'DeNeve'
                        else:
                            dining_hall = 'DeNeve'  # default
                        
                        category = row.get('Category', '')
                        dining_tag = f"dining:{dining_hall}"
                        category_tag = f"category:{category}"
                        tags = (dining_tag, category_tag)
                        
                        meal_str = (row.get('Meal') or '').strip()
                        if meal_str:
                            tags += (f"meal:{meal_str}",)
                        
                        name_lower = (row.get('Food Item') or '').lower()
                        if any(word in name_lower for word in ['vegan', 'impossible']):
                            tags += ('vegan',)
                        elif not any(word in name_lower for word in ['chicken', 'beef', 'pork', 'sausage', 'burger', 'cheese']):
                            tags += ('vegetarian',)
                        
                        potassium = float(row['Potassium (mg)']) if row.get('Potassium (mg)') else 0
                        iron = float(row['Iron (mg)']) if row.get('Iron (mg)') else 0
                        food_name = (row.get('Food Item') or '').replace('Sealed', 'Salad')
                        
                        catalog.append(Food(
                            name=food_name,
                            calories=calories,
                            protein=protein,
                            carbs=carbs,
                            fat=fat,
                            potassium=potassium,
                            iron=iron,
                            tags=tags
                        ))
        except (FileNotFoundError, Exception):
            continue
    
    if not catalog:
        catalog = [
            Food("Bruin Burger", 459, 32.66, 25, 21.1, 574.34, 5.11, ("dining:DeNeve", "meal:Lunch")),
            Food("Impossible Burger", 397, 21.19, 20, 26.32, 816.03, 0.58, ("vegan", "dining:DeNeve", "meal:Lunch")),
        ]
    return catalog

CATALOG: List[Food] = load_ucla_catalog()

DINING_TAGS = ("DeNeve", "BruinPlate", "Rendezvous", "BCafe")
DIET_TAGS = ("vegan","vegetarian","pescatarian","halal","gluten-free")

# -----------------------------
# Core calculations
# -----------------------------
def tdee_estimate(
    weight_lbs: float,
    height_in: float,
    age: int,
    sex: str,
    activity: str = "moderate",
) -> int:
    """
    Estimate TDEE (kcal/day) via Mifflin–St Jeor + activity factor.
    sex: 'male' or 'female' (case-insensitive; defaults to female otherwise)
    activity ∈ {sedentary, light, moderate, active, athlete}
    """
    weight_kg = weight_lbs * 0.45359237
    height_cm = height_in * 2.54
    if str(sex).lower() in ("m", "male"):
        bmr = 10 * weight_kg + 6.25 * height_cm - 5 * age + 5
    else:
        bmr = 10 * weight_kg + 6.25 * height_cm - 5 * age - 161

    act_map = {
        "sedentary": 1.2,
        "light": 1.375,
        "moderate": 1.55,
        "active": 1.725,
        "athlete": 1.9,
    }
    factor = act_map.get(str(activity).lower(), 1.55)
    return int(round(bmr * factor))

def macro_targets(calories: int, style: str = "balanced") -> Tuple[int, int, int]:
    """
    Return (protein_g, carbs_g, fat_g) based on style splits:
      - balanced:     25% P / 45% C / 30% F
      - high-protein: 35% P / 40% C / 25% F
      - low-carb:     30% P / 25% C / 45% F
    """
    styles = {
        "balanced": (0.25, 0.45, 0.30),
        "high-protein": (0.35, 0.40, 0.25),
        "low-carb": (0.30, 0.25, 0.45),
    }
    p_pct, c_pct, f_pct = styles.get(style, styles["balanced"])
    protein_g = int((calories * p_pct) / 4)
    carbs_g   = int((calories * c_pct) / 4)
    fat_g     = int((calories * f_pct) / 9)
    return protein_g, carbs_g, fat_g

# -----------------------------
# Catalog utilities
# -----------------------------
def filter_foods(
    foods: Iterable[Food],
    dining: Optional[Iterable[str]] = None,
    diet: Optional[Iterable[str]] = None,
    meal: Optional[Iterable[str]] = None,
) -> List[Food]:
    """
    Filter foods by dining halls and diet tags.
    - dining: e.g., ["BruinPlate","Rendezvous"]
    - diet:   e.g., ["vegan","halal"]
    """
    dining = tuple(dining or ())
    diet = tuple(diet or ())
    meal = tuple(meal or ())

    out: List[Food] = []
    for f in foods:
        # Dining filter
        if dining:
            if not any(f"dining:{d}" in f.tags for d in dining):
                continue
        # Diet filter (all required diet tags must be present if in our known set)
        if diet:
            normalized = tuple(t for t in diet if t in DIET_TAGS)
            if not all(t in f.tags for t in normalized):
                continue
        # Meal filter (expects exact meal tags like 'meal:Breakfast')
        if meal:
            normalized_meals = tuple(f"meal:{m}" for m in meal)
            if not any(t in f.tags for t in normalized_meals):
                continue
        out.append(f)
    # Fallback to original foods if everything filtered out
    return out or list(foods)

# -----------------------------
# Planning (demo-quality)
# -----------------------------
def build_plan(foods: List[Food], calories_target: int, protein_target: int = 0, max_items: int = 6) -> List[Food]:
    """
    Improved selection to hit calorie and protein targets more accurately.
    """
    if not foods:
        return []
    
    bag: List[Food] = []
    current_cals = 0
    current_protein = 0
    
    # Sort foods by protein density (protein per calorie)
    foods_by_protein = sorted(foods, key=lambda x: x.protein / max(x.calories, 1), reverse=True)
    
    # First: Add high-protein foods until protein target is met
    if protein_target > 0:
        for food in foods_by_protein:
            if current_protein >= protein_target:
                break
            if len(bag) < max_items and current_cals + food.calories <= calories_target * 1.2:
                bag.append(food)
                current_cals += food.calories
                current_protein += food.protein
    
    # Second: Fill remaining calories with any available foods
    remaining_foods = [f for f in foods if f not in bag]
    foods_by_calories = sorted(remaining_foods, key=lambda x: x.calories, reverse=True)
    
    for food in foods_by_calories:
        if len(bag) >= max_items:
            break
        if current_cals + food.calories <= calories_target * 1.2:
            bag.append(food)
            current_cals += food.calories
            current_protein += food.protein
    
    # If still under target, add more foods regardless of slight overage
    if current_cals < calories_target * 0.8 and len(bag) < max_items:
        for food in remaining_foods:
            if len(bag) >= max_items:
                break
            if food not in bag:
                bag.append(food)
                current_cals += food.calories
                current_protein += food.protein
    
    return bag

def summarize_plan(plan: Iterable[Food]) -> Dict[str, float]:
    total_cals = sum(f.calories for f in plan)
    protein = sum(f.protein for f in plan)
    carbs = sum(f.carbs for f in plan)
    fat = sum(f.fat for f in plan)
    potassium = sum(f.potassium for f in plan)
    iron = sum(f.iron for f in plan)
    return {
        "calories": float(total_cals),
        "protein": float(protein),
        "carbs": float(carbs),
        "fat": float(fat),
        "potassium": float(potassium),
        "iron": float(iron),
    }

# -----------------------------
# Assistant (rule-based demo)
# -----------------------------
_ASSIST_TIPS = [
    "Hydrate and prioritize protein with each meal.",
    "A small deficit (200–500 kcal) is sustainable for cutting.",
    "Walking UCLA hills adds up—keep moving!",
    "Colorful plates usually mean better micronutrients.",
]

def assistant_reply(message: str) -> str:
    msg = (message or "").lower()
    if any(greet in msg for greet in ("hi", "hello", "hey", "yo", "sup")):
        return "Hey! I’m BCal. Share your calories or goal (cut/recomp/bulk), dining halls, and diet prefs to draft a campus-friendly plan."
    if "bulk" in msg:
        return "Bulking tip: run +250–400 kcal over maintenance with 0.7–1.0 g protein per lb bodyweight. I can sketch a day when you share calories."
    if "cut" in msg or "deficit" in msg:
        return "Cut smart: 200–500 kcal deficit, emphasize protein + fiber. Tell me your calories and I’ll build a day plan."
    if "protein" in msg:
        return "Rule of thumb: 0.7–1.0 g protein per lb bodyweight. Tofu, Greek yogurt, legumes, lean meats all help."
    if "plan" in msg or "meal" in msg:
        return "Set calories + preferences, filter dining halls, then build a plan. I’ll aim near target and summarize macros."
    if "tdee" in msg or "maintenance" in msg:
        return "Use TDEE (Mifflin–St Jeor × activity). Once you have maintenance, we can set a deficit or surplus and macros."
    return f"I can help with calories, macros, and UCLA dining filters. {random.choice(_ASSIST_TIPS)}"

# -----------------------------
# Serialization helpers
# -----------------------------
def plan_to_dict(plan: Iterable[Food]) -> List[Dict]:
    return [f.to_dict() for f in plan]

def dict_to_food(d: Dict) -> Food:
    return Food(
      name=d["name"],
      calories=int(d["calories"]),
      protein=float(d["protein"]),
      carbs=float(d["carbs"]),
      fat=float(d["fat"]),
      tags=tuple(d.get("tags", ()))
    )
