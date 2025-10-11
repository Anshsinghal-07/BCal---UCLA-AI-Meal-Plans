import streamlit as st
import google.generativeai as genai
import json
from bcal_core import (
    CATALOG, tdee_estimate, macro_targets, filter_foods,
    build_plan, summarize_plan, assistant_reply
)

@st.cache_resource
def configure_gemini():
    import os
    api_key = os.environ.get("GOOGLE_API_KEY") or st.secrets.get("GOOGLE_API_KEY", "")
    if not api_key:
        st.warning("GOOGLE_API_KEY not set. Add it to environment or st.secrets.")
    genai.configure(api_key=api_key)
    return True

def prepare_food_context():
    """Prepare food catalog as context for the LLM"""
    context = "Available UCLA Dining Foods:\n"
    for food in CATALOG:
        context += f"- {food.name}: {food.calories} cal, {food.protein}g protein, {food.carbs}g carbs, {food.fat}g fat, {food.potassium}mg potassium, {food.iron}mg iron (Tags: {', '.join(food.tags)})\n"
    return context

def call_gemini_llm(user_message: str, food_context: str, conversation_history: list = None) -> dict:
    """Call Google Gemini to interpret user intent and extract parameters"""
    configure_gemini()
    
    # Add conversation context
    history_context = ""
    if conversation_history:
        recent_messages = conversation_history[-6:]  # Last 3 exchanges
        history_context = "\nRecent conversation:\n"
        for msg in recent_messages:
            history_context += f"{msg['role']}: {msg['content'][:100]}...\n"
    
    system_prompt = f"""You are BCal, a friendly UCLA dining nutrition assistant. You're helpful, conversational, and encouraging - like a knowledgeable friend who cares about students' health and goals.

{food_context}{history_context}

Personality traits:
- Be warm and encouraging ("Great choice!", "I love that you're focusing on protein!")
- Ask follow-up questions when helpful ("How's your energy been?", "Any foods you're craving?")
- Give context and tips ("This combo will keep you full", "Perfect for post-workout")
- Be conversational, not robotic
- Show enthusiasm for helping with their goals
- Remember they're busy students - be practical

Understand preferences and respond naturally:
- Dietary restrictions, food likes/dislikes, health goals, taste preferences
- Acknowledge their goals ("Since you're cutting...", "For bulking, this is perfect...")
- Give encouraging feedback ("You're crushing those protein goals!")

NEVER generate code, programming syntax, or technical implementations. Always respond in natural, friendly language.

Respond with a natural, conversational message. If the user wants meal planning, acknowledge their request and mention you'll create a plan for them. Do not use JSON, code blocks, or technical formatting - just friendly, helpful text.

Be the supportive nutrition friend every UCLA student needs!
"""

    try:
        prompt = f"{system_prompt}\n\n{user_message}"
        generation_config = {"temperature": 0.7, "max_output_tokens": 1000}
        candidate_models = [
            # Prefer models confirmed available from your account listing
            "gemini-2.5-flash",
            "gemini-flash-latest",
            "gemini-2.0-flash",
            "gemini-pro-latest",
        ]
        last_error = None
        result = None
        for model_name in candidate_models:
            try:
                model = genai.GenerativeModel(model_name)
                result = model.generate_content(prompt, generation_config=generation_config)
                # Extract usable text
                llm_response = ""
                try:
                    llm_response = result.text or ""
                except Exception:
                    llm_response = ""
                if not llm_response and getattr(result, "candidates", None):
                    cand = result.candidates[0]
                    parts = getattr(getattr(cand, "content", object()), "parts", [])
                    texts = []
                    for p in parts or []:
                        t = getattr(p, "text", None)
                        if t:
                            texts.append(t)
                    llm_response = "\n".join(texts).strip()
                if llm_response:
                    break
                # If no text (e.g., safety blocked), try next model
                last_error = RuntimeError("Empty LLM response; trying next model")
                result = None
                continue
            except Exception as inner_e:
                last_error = inner_e
                continue
        if result is None:
            raise last_error or RuntimeError("No Gemini model succeeded.")
        # At this point, ensure llm_response is defined
        try:
            llm_response  # type: ignore
        except NameError:
            try:
                llm_response = result.text or ""
            except Exception:
                llm_response = ""
        if not llm_response:
            # Final safety fallback
            return {"intent": "general", "response_text": "I couldn't generate a response right now. Please try again."}

        # Return natural language response
        return {"intent": "general", "response_text": llm_response}
            
    except Exception as e:
        st.error(f"Gemini API error: {str(e)}")
        return {"intent": "error", "response_text": "Sorry, I encountered an error. Please try again."}

def enhanced_assistant_reply(message: str) -> str:
    """Enhanced assistant using Google Gemini LLM"""
    
    # Get food context
    food_context = prepare_food_context()
    
    # Get conversation history for context
    history = st.session_state.get('messages', [])
    
    # Call Gemini to interpret intent
    llm_result = call_gemini_llm(message, food_context, history)
    
    intent = llm_result.get("intent", "general")
    
    # If intent is general, check for meal planning keywords
    if intent == "general":
        meal_keywords = ['meal plan', 'plan', 'breakfast', 'lunch', 'dinner', 'calories', 'protein', 'food', 'eat', 'menu']
        if any(keyword in message.lower() for keyword in meal_keywords):
            intent = "meal_plan"
    
    def _sanitize(text: str) -> str:
        return text

    # Handle meal planning
    if intent == "meal_plan":
        # Extract numbers directly from message as fallback
        import re
        cal_match = re.search(r'(\d+)\s*cal', message.lower())
        protein_match = re.search(r'(\d+)\s*g', message.lower())
        
        # Also check for "cutting" context to set reasonable calorie default
        is_cutting = any(word in message.lower() for word in ['cut', 'cutting', 'lose weight', 'deficit'])
        
        target_cals = llm_result.get("calorie_target")
        if not target_cals and cal_match:
            target_cals = int(cal_match.group(1))
        # Set cutting-appropriate calories if no target specified
        if not target_cals:
            target_cals = 1800 if is_cutting else 2000
        
        target_protein = llm_result.get("protein_target")
        if not target_protein and protein_match:
            target_protein = int(protein_match.group(1))
        target_protein = target_protein or 0
        
        # Filter foods based on preferences
        filtered_foods = CATALOG
        
        # Apply dietary preferences
        dietary_prefs = llm_result.get("dietary_prefs", [])
        if dietary_prefs:
            filtered_foods = filter_foods(filtered_foods, diet=dietary_prefs)
        
        # Filter out disliked foods
        food_dislikes = llm_result.get("food_dislikes", [])
        if food_dislikes:
            filtered_foods = [f for f in filtered_foods if not any(dislike.lower() in f.name.lower() for dislike in food_dislikes)]
        
        # Prioritize liked foods
        food_likes = llm_result.get("food_likes", [])
        if food_likes:
            liked_foods = [f for f in filtered_foods if any(like.lower() in f.name.lower() for like in food_likes)]
            other_foods = [f for f in filtered_foods if f not in liked_foods]
            filtered_foods = liked_foods + other_foods
        
        # Build meal plan with filtered foods
        plan = build_plan(filtered_foods, target_cals, target_protein, max_items=6)
        summary = summarize_plan(plan)
        
        # Check if protein target is met
        protein_met = summary['protein'] >= target_protein if target_protein > 0 else True
        
        # Check if this is a single meal request
        meal_type = llm_result.get("meal_type")
        is_single_meal = meal_type in ["breakfast", "lunch", "dinner"]
        
        # Build response based on request type
        raw_intro = llm_result.get("response_text", "") or ""
        if is_single_meal:
            # For single meal, use LLM response and add our meal plan
            response = raw_intro.strip() + "\n\n" if raw_intro.strip() else f"Perfect! Here's a great {meal_type} plan for you 😊\n\n"
        else:
            # For full day plans
            def _looks_like_full_plan(text: str) -> bool:
                tl = text.lower()
                return any(k in tl for k in ["breakfast:", "lunch:", "dinner:", "daily totals", "daily meal plan"]) or len(text) > 220
            if _looks_like_full_plan(raw_intro):
                response = "Perfect! I've got a great meal plan for you 😊\n\n"
            else:
                response = (raw_intro.strip() + "\n\n") if raw_intro.strip() else "Perfect! I've got a great meal plan for you 😊\n\n"
        
        # Add encouraging context
        goal_context = llm_result.get("goal_context")
        if goal_context == "cutting":
            response += "\n*This plan is designed to help you cut while keeping you satisfied and energized! 💪*\n"
        elif goal_context == "bulking":
            response += "\n*This plan will fuel your gains - let's get those calories in! 🔥*\n"
        
        # Show customizations warmly
        prefs_mentioned = []
        if dietary_prefs: prefs_mentioned.append(f"{', '.join(dietary_prefs)} friendly")
        if food_likes: prefs_mentioned.append(f"featuring your favorites: {', '.join(food_likes[:2])}")
        if food_dislikes: prefs_mentioned.append(f"avoiding {', '.join(food_dislikes[:2])}")
        
        if prefs_mentioned:
            response += f"\n*Customized just for you: {', '.join(prefs_mentioned)}* ✨\n"
        response += f"\n**Daily Meal Plan ({target_cals} calories"
        if target_protein > 0:
            response += f", {target_protein}g+ protein target"
        response += "):**\n\n"
        
        # Find best dining hall for each meal based on user conditions
        dining_halls = ["DeNeve", "BruinPlate"]
        
        def select_best_hall_for_meal(meal_name, cal_target, prot_target):
            best_hall = None
            best_score = -1
            
            for hall in dining_halls:
                hall_foods = filter_foods(filtered_foods, meal=[meal_name], dining=[hall])
                if not hall_foods:
                    continue
                
                # Score based on how well it can meet targets
                test_plan = build_plan(hall_foods, cal_target, prot_target, max_items=6)
                test_summary = summarize_plan(test_plan)
                
                # Score: closer to targets = better
                cal_score = 1 - abs(test_summary['calories'] - cal_target) / cal_target
                prot_score = 1 - abs(test_summary['protein'] - prot_target) / max(prot_target, 1) if prot_target > 0 else 0.5
                total_score = cal_score + prot_score
                
                if total_score > best_score:
                    best_score = total_score
                    best_hall = hall
            
            return best_hall or dining_halls[0]
        
        # Allocate calories: 30% breakfast, 40% lunch, 30% dinner
        cal_b, cal_l, cal_d = int(target_cals*0.3), int(target_cals*0.4), target_cals - int(target_cals*0.3) - int(target_cals*0.4)
        prot_b = int((target_protein or 0) * 0.3)
        prot_l = int((target_protein or 0) * 0.4)
        prot_d = (target_protein or 0) - prot_b - prot_l
        
        # Select best dining hall for each meal
        breakfast_hall = select_best_hall_for_meal("Breakfast", cal_b, prot_b)
        lunch_hall = select_best_hall_for_meal("Lunch", cal_l, prot_l)
        dinner_hall = select_best_hall_for_meal("Dinner", cal_d, prot_d)
        
        # Exclude low-calorie items helper
        def exclude_low_cal(foods, min_cal=100):
            selected = [f for f in foods if f.calories >= min_cal]
            return selected or list(foods)
        
        # Handle single meal vs full day
        if is_single_meal:
            # For single meal, use all calories/protein for that meal
            if meal_type == "breakfast":
                meal_hall = select_best_hall_for_meal("Breakfast", target_cals, target_protein)
                meal_foods = filter_foods(filtered_foods, meal=["Breakfast"], dining=[meal_hall])
                meal_foods = exclude_low_cal(meal_foods)
                breakfast = build_plan(meal_foods, target_cals, target_protein, max_items=6)
                lunch = dinner = []
            elif meal_type == "lunch":
                meal_hall = select_best_hall_for_meal("Lunch", target_cals, target_protein)
                meal_foods = filter_foods(filtered_foods, meal=["Lunch"], dining=[meal_hall])
                meal_foods = exclude_low_cal(meal_foods)
                lunch = build_plan(meal_foods, target_cals, target_protein, max_items=6)
                breakfast = dinner = []
            else:  # dinner
                meal_hall = select_best_hall_for_meal("Dinner", target_cals, target_protein)
                meal_foods = filter_foods(filtered_foods, meal=["Dinner"], dining=[meal_hall])
                meal_foods = exclude_low_cal(meal_foods)
                dinner = build_plan(meal_foods, target_cals, target_protein, max_items=6)
                breakfast = lunch = []
        else:
            # Build per-meal plans from selected dining halls
            breakfast_foods = filter_foods(filtered_foods, meal=["Breakfast"], dining=[breakfast_hall])
            lunch_foods = filter_foods(filtered_foods, meal=["Lunch"], dining=[lunch_hall])
            dinner_foods = filter_foods(filtered_foods, meal=["Dinner"], dining=[dinner_hall])
            
            breakfast_foods = exclude_low_cal(breakfast_foods)
            lunch_foods = exclude_low_cal(lunch_foods)
            dinner_foods = exclude_low_cal(dinner_foods)

            breakfast = build_plan(breakfast_foods, cal_b, prot_b, max_items=6)
            lunch = build_plan(lunch_foods, cal_l, prot_l, max_items=6)
            dinner = build_plan(dinner_foods, cal_d, prot_d, max_items=6)

        # If a meal is under target, duplicate highest-calorie items to reach goal (allow repeats)
        def top_up(meal_items, pool, cal_target):
            if not pool:
                return meal_items
            summary = summarize_plan(meal_items)
            # cap iterations to avoid infinite loops
            tries = 0
            highest = sorted(pool, key=lambda x: x.calories, reverse=True)[0]
            while summary['calories'] < max(0.9 * cal_target, cal_target - 150) and tries < 10:
                meal_items.append(highest)
                summary = summarize_plan(meal_items)
                tries += 1
            return meal_items

        # Only do full-day optimization for full-day plans
        if not is_single_meal:
            breakfast = top_up(breakfast, breakfast_foods, cal_b)
            lunch = top_up(lunch, lunch_foods, cal_l)
            dinner = top_up(dinner, dinner_foods, cal_d)

            # Tighten daily calories to within ±100 of target by trimming lowest-calorie items
            def tighten_to_target(b_list, l_list, d_list, target):
                import itertools
                def total(items):
                    return summarize_plan(items)['calories']
                all_lists = [b_list, l_list, d_list]
                def pick_lowest():
                    candidates = []
                    for idx, lst in enumerate(all_lists):
                        if lst:
                            if len(lst) >= 1:
                                lowest = min(lst, key=lambda x: x.calories)
                                candidates.append((lowest.calories, idx, lowest))
                    if not candidates:
                        return None
                    return sorted(candidates, key=lambda x: x[0])[0]

                combined = list(itertools.chain.from_iterable(all_lists))
                cur = total(combined)
                guard = 0
                while cur > target + 100 and guard < 20:
                    choice = pick_lowest()
                    if not choice:
                        break
                    _, lst_idx, item = choice
                    try:
                        all_lists[lst_idx].remove(item)
                    except ValueError:
                        break
                    combined = list(itertools.chain.from_iterable(all_lists))
                    cur = total(combined)
                    guard += 1
                return all_lists[0], all_lists[1], all_lists[2]

            breakfast, lunch, dinner = tighten_to_target(breakfast, lunch, dinner, target_cals)
        
        def get_location_display(food):
            for tag in food.tags:
                if tag.startswith('dining:'):
                    hall = tag.replace('dining:', '')
                    if hall == 'DeNeve':
                        return " (De Neve)"
                    elif hall == 'BruinPlate':
                        return " (Bruin Plate)"
                    else:
                        return f" ({hall})"
            return ""
        
        if breakfast:
            response += "**Breakfast:**\n"
            for food in breakfast:
                location = get_location_display(food)
                response += f"- {food.name}{location} ({food.calories} cal, {food.protein}g protein)\n"
        
        if lunch:
            response += "\n**Lunch:**\n"
            for food in lunch:
                location = get_location_display(food)
                response += f"- {food.name}{location} ({food.calories} cal, {food.protein}g protein)\n"
        
        if dinner:
            response += "\n**Dinner:**\n"
            for food in dinner:
                location = get_location_display(food)
                response += f"- {food.name}{location} ({food.calories} cal, {food.protein}g protein)\n"
        
        day_summary = summarize_plan(breakfast + lunch + dinner)
        
        # Show totals (daily for full day, meal totals for single meal)
        if is_single_meal:
            response += f"\n**{meal_type.title()} Totals:**\n"
        else:
            response += f"\n**Daily Totals:**\n"
            
        response += f"- Calories: {int(day_summary['calories'])} {'✅' if abs(day_summary['calories'] - target_cals) <= target_cals * 0.1 else '❌'} ({target_cals} target)\n"
        if target_protein > 0:
            response += f"- Protein: {day_summary['protein']:.1f}g {'✅' if day_summary['protein'] >= target_protein else '❌'} ({target_protein}g target)\n"
        else:
            response += f"- Protein: {day_summary['protein']:.1f}g\n"
        response += f"- Carbs: {day_summary['carbs']:.1f}g\n"
        response += f"- Fat: {day_summary['fat']:.1f}g\n"
        response += f"- Potassium: {day_summary['potassium']:.1f}mg\n"
        response += f"- Iron: {day_summary['iron']:.1f}mg"
        
        # Suggest multiples if targets not met
        cal_deficit = target_cals - day_summary['calories']
        protein_deficit = target_protein - day_summary['protein'] if target_protein > 0 else 0
        all_foods = breakfast + lunch + dinner
        
        if cal_deficit > target_cals * 0.1 or protein_deficit > 10:
            response += "\n\n**💡 Pro tip to crush your goals:**\n"
            
            if protein_deficit > 10 and all_foods:
                best_protein = max(all_foods, key=lambda x: x.protein)
                servings_needed = max(1, int(protein_deficit / best_protein.protein))
                response += f"- Grab {servings_needed} more {best_protein.name} to boost your protein! (+{servings_needed * best_protein.calories} cal, +{servings_needed * best_protein.protein:.1f}g protein) 🥚\n"
            
            if cal_deficit > target_cals * 0.1 and all_foods:
                best_calorie = max(all_foods, key=lambda x: x.calories)
                servings_needed = max(1, int(cal_deficit / best_calorie.calories))
                response += f"- Double up on {best_calorie.name} to hit those calories! (+{servings_needed * best_calorie.calories} cal) 🍽️\n"
            
            response += "\nYou've got this! 💪"
        
        return _sanitize(response)
    
    # Handle food info queries
    elif intent == "food_info":
        specific_food = (llm_result.get("specific_food") or "").lower()
        for food in CATALOG:
            if specific_food in food.name.lower():
                return f"**{food.name}**\n- Calories: {food.calories}\n- Protein: {food.protein}g\n- Carbs: {food.carbs}g\n- Fat: {food.fat}g\n- Potassium: {food.potassium}mg\n- Iron: {food.iron}mg\n- Tags: {', '.join(food.tags)}"
        return "Sorry, I couldn't find that food in our catalog."
    
    # Handle dining hall queries
    elif intent == "dining_hall":
        hall = (llm_result.get("dining_hall") or "").lower().replace(" ", "")
        hall_foods = [f for f in CATALOG if f"dining:{hall}" in [tag.lower() for tag in f.tags]]
        if hall_foods:
            response = f"**{hall.title()} Menu:**\n"
            for food in hall_foods:
                response += f"- {food.name} ({food.calories} cal, {food.protein}g protein)\n"
            return response
        return f"Sorry, I don't have menu information for {hall}."
    
    # General responses with personality
    base_response = llm_result.get("response_text", "Hey there! I'm BCal, your UCLA dining nutrition buddy! 😊 Tell me about your goals, preferences, or what you're craving - I'll help you eat well and feel great!")
    
    # Add encouraging follow-ups
    msg_lower = message.lower()
    if any(word in msg_lower for word in ['hate', 'dislike', 'avoid', 'allergic']):
        base_response += "\n\nGot it! I'll make sure to avoid those in your meal plans. Your preferences matter! 👍"
    elif any(word in msg_lower for word in ['love', 'like', 'favorite', 'prefer']):
        base_response += "\n\nAwesome taste! I'll definitely prioritize those foods you love. Life's too short for boring meals! 🌟"
    elif any(word in msg_lower for word in ['tired', 'stressed', 'busy']):
        base_response += "\n\nI hear you! Let's find some easy, energizing options that'll keep you going strong. 💪"
    
    return base_response

# Streamlit UI
st.title("🍽️ BCal - UCLA Meal Planning Chatbot")
st.set_page_config(page_title="BCal — UCLA AI Nutrition Coach", layout="wide")

# Minimal top caption
st.caption("Powered by Google Gemini")

# Sidebar with info
with st.sidebar:
    st.header("Quick Tips")
    st.write("Try asking:")
    st.write("- 'Plan a 2000 calorie day with 150g protein'")
    st.write("- 'What's the nutrition info for chicken breast?'")
    st.write("- 'Show me the B-Cafe menu'")
    st.write("- 'I need a high protein breakfast'")

if "messages" not in st.session_state:
    st.session_state.messages = []

# Display chat history
for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])

# Chat input
if prompt := st.chat_input("Ask about meal planning, calories, or nutrition..."):
    # Add user message
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)
    
    # Generate and add assistant response
    with st.spinner("Thinking..."):
        response = enhanced_assistant_reply(prompt)
    
    st.session_state.messages.append({"role": "assistant", "content": response})
    with st.chat_message("assistant"):
        st.markdown(response)
    
    # Force rerun to show updated messages
    st.rerun()

