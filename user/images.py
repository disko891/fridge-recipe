"""요리와 재료에 맞는 그림을 고르는 파일. 그림 파일은 static 폴더에 있음"""

# 요리 이름에 들어 있는 말로 그림을 고름. 위에서부터 먼저 맞는 것을 씀
DISH = [
    ("주먹밥", "rice_ball"), ("김밥", "kimbap"), ("카레", "curry_rice"), ("떡볶이", "tteokbokki"),
    ("볶음밥", "rice_dish"), ("비빔밥", "rice_dish"), ("덮밥", "rice_dish"), ("오므라이스", "rice_dish"),
    ("파스타", "spaghetti"), ("스파게티", "spaghetti"), ("국수", "steaming_bowl"), ("라면", "steaming_bowl"),
    ("샐러드", "green_salad"), ("나물", "green_salad"), ("무침", "green_salad"),
    ("찌개", "pot_of_food"), ("탕", "pot_of_food"), ("죽", "pot_of_food"),
    ("계란말이", "cooking"), ("계란찜", "cooking"),
]
# 이름의 마지막 글자로 고르는 것 (예: 김치전, 미역국)
DISH_END = {"전": "jeon", "국": "pot_of_food"}
DEFAULT_DISH = "shallow_pan_of_food"  # 볶음, 조림 등 나머지

INGREDIENT = {
    "계란": "egg", "김치": "kimchi", "대파": "green_onion", "양파": "onion", "당근": "carrot", "감자": "potato",
    "두부": "tofu", "순두부": "tofu", "밥": "cooked_rice", "돼지고기": "bacon", "베이컨": "bacon",
    "소고기": "cut_of_meat", "닭고기": "poultry_leg", "참치캔": "fish", "토마토": "tomato", "오이": "cucumber",
    "새우": "shrimp", "오징어": "squid", "고구마": "roasted_sweet_potato", "우유": "glass_of_milk",
    "시금치": "leafy_green", "양상추": "leafy_green", "어묵": "fish_cake_with_swirl",
}


def dish_image(name):
    """요리 이름에 맞는 그림 파일 위치"""
    if name[-1:] in DISH_END:
        return f"static/{DISH_END[name[-1:]]}.png"
    for word, image in DISH:
        if word in name:
            return f"static/{image}.png"
    return f"static/{DEFAULT_DISH}.png"


def with_icon(name):
    """재료 이름 앞에 작은 그림을 붙임. 그림이 없는 재료는 이름만"""
    if name in INGREDIENT:
        return f"![{name}](app/static/{INGREDIENT[name]}.png) {name}"
    return name
