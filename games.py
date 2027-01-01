"""Sports games for SportsHub: trivia, guess the athlete, penalty shootout and hangman."""
import random
import re
import unicodedata

# ---------------------------------------------------------------- trivia
# Each question: (text, right answer, wrong, wrong, wrong)
TRIVIA = {
    "football": ("⚽ Football", [
        ("Which country won the first FIFA World Cup in 1930?", "Uruguay", "Brazil", "Argentina", "Italy"),
        ("How many players does each team start with?", "11", "9", "10", "12"),
        ("Which country has won the most men's World Cups?", "Brazil", "Germany", "Italy", "Argentina"),
        ("Which club plays at Anfield?", "Liverpool", "Everton", "Arsenal", "Leeds"),
        ("Who scored the 'Hand of God' goal?", "Diego Maradona", "Pelé", "Lionel Messi", "Johan Cruyff"),
        ("Who won the 2022 men's World Cup?", "Argentina", "France", "Croatia", "Brazil"),
        ("How far is the penalty spot from the goal line?", "12 yards", "10 yards", "14 yards", "18 yards"),
        ("Which English club went unbeaten in the 2003-04 league season?", "Arsenal", "Chelsea", "Manchester United", "Liverpool"),
    ]),
    "basketball": ("🏀 Basketball", [
        ("How high is an NBA hoop?", "10 feet", "9 feet", "11 feet", "12 feet"),
        ("How many players per team are on court?", "5", "4", "6", "7"),
        ("Who invented basketball?", "James Naismith", "William Morgan", "Walter Camp", "Abner Doubleday"),
        ("Which team did Michael Jordan win six titles with?", "Chicago Bulls", "Boston Celtics", "LA Lakers", "Detroit Pistons"),
        ("How long is the NBA shot clock?", "24 seconds", "20 seconds", "30 seconds", "35 seconds"),
        ("Who scored 100 points in a single NBA game?", "Wilt Chamberlain", "Kobe Bryant", "Michael Jordan", "LeBron James"),
    ]),
    "tennis": ("🎾 Tennis", [
        ("Which Grand Slam is played on grass?", "Wimbledon", "French Open", "US Open", "Australian Open"),
        ("What is a score of zero called?", "Love", "Nil", "Duck", "Blank"),
        ("Which Grand Slam is played on clay?", "French Open", "Wimbledon", "US Open", "Australian Open"),
        ("What comes after 30 in a game?", "40", "45", "50", "35"),
        ("Who has won the most French Open men's singles titles?", "Rafael Nadal", "Björn Borg", "Novak Djokovic", "Roger Federer"),
        ("In which city is the Australian Open held?", "Melbourne", "Sydney", "Brisbane", "Perth"),
    ]),
    "general": ("🏅 Olympics & more", [
        ("How often are the Summer Olympics normally held?", "Every 4 years", "Every 2 years", "Every 3 years", "Every 5 years"),
        ("How many rings are on the Olympic flag?", "5", "4", "6", "7"),
        ("How long is a marathon, to the nearest kilometre?", "42 km", "40 km", "45 km", "38 km"),
        ("What is the maximum break in snooker without a free ball?", "147", "155", "180", "100"),
        ("What is the highest score with three darts?", "180", "150", "170", "200"),
        ("How many balls are in a standard cricket over?", "6", "5", "8", "10"),
        ("In golf, what is one under par on a hole called?", "Birdie", "Eagle", "Bogey", "Albatross"),
    ]),
}

def new_trivia(category):
    if category == "mixed":
        label, pool = "Mixed", [q for _, qs in TRIVIA.values() for q in qs]
    else:
        label, pool = TRIVIA[category]
    qs = []
    for text, right, *wrong in random.sample(pool, 5):
        opts = [right] + wrong
        random.shuffle(opts)
        qs.append({"q": text, "opts": opts, "answer": opts.index(right)})
    return {"label": label, "qs": qs, "i": 0, "score": 0, "answered": False}


def trivia_verdict(score, total):
    if score == total:
        return "🏆 Perfect round!"
    if score * 2 >= total:
        return "👏 Nice work."
    return "💪 Keep practising."


# ---------------------------------------------------------------- guess the athlete
# (name, other accepted answers, sport, clues from hardest to easiest)
_ATHLETES = [
    ("Lionel Messi", ("messi", "leo messi"), "Football",
     ["I was born in Rosario.", "I spent most of my career at one Spanish club.", "I captained Argentina to the 2022 World Cup."]),
    ("Cristiano Ronaldo", ("ronaldo", "cr7"), "Football",
     ["I was born on the island of Madeira.", "I have played in England, Spain and Italy.", "I captained Portugal to Euro 2016."]),
    ("Usain Bolt", ("bolt",), "Athletics",
     ["I once wanted to be a footballer.", "I am from Jamaica.", "I set the 100m world record of 9.58 seconds."]),
    ("Serena Williams", ("serena",), "Tennis",
     ["I grew up partly in Compton, California.", "My older sister is also a champion.", "I won 23 Grand Slam singles titles."]),
    ("Roger Federer", ("federer",), "Tennis",
     ["I was a ball boy in Basel.", "I am from Switzerland.", "I won eight Wimbledon men's singles titles."]),
    ("Michael Jordan", ("jordan", "mj"), "Basketball",
     ["I once played minor league baseball.", "I wore number 23.", "I won six NBA titles with Chicago."]),
    ("LeBron James", ("lebron",), "Basketball",
     ["I was born in Akron, Ohio.", "I went to the NBA straight from high school.", "I won titles with Miami, Cleveland and LA."]),
    ("Michael Phelps", ("phelps",), "Swimming",
     ["I was born in Baltimore.", "I won eight golds at one Games in Beijing.", "I have 23 Olympic gold medals."]),
    ("Lewis Hamilton", ("hamilton",), "Formula 1",
     ["I was born in Stevenage.", "I made my F1 debut with McLaren.", "I have won seven world championships."]),
    ("Tiger Woods", ("tiger", "woods"), "Golf",
     ["I putted on TV as a toddler.", "I won the Masters by 12 shots in 1997.", "I am famous for wearing red on Sundays."]),
    ("Muhammad Ali", ("ali", "cassius clay"), "Boxing",
     ["I won Olympic gold in 1960.", "I fought in the 'Rumble in the Jungle'.", "I said I float like a butterfly."]),
    ("Sachin Tendulkar", ("tendulkar", "sachin"), "Cricket",
     ["I made my Test debut at 16.", "I played for India for 24 years.", "I scored 100 international centuries."]),
]


def _norm(text):
    text = unicodedata.normalize("NFKD", text.lower())
    return " ".join(re.findall(r"[a-z0-9]+", text))


def new_athlete():
    return {"a": random.choice(_ATHLETES), "shown": 1}


def athlete_check(game, text):
    name, aliases, _, _ = game["a"]
    return _norm(text) in {_norm(n) for n in (name,) + aliases}


# ---------------------------------------------------------------- penalty shootout
PK_ROUNDS = 5
PK_DIRS = {"l": "⬅️ Left", "c": "⬆️ Centre", "r": "➡️ Right"}


def new_penalties():
    return {"round": 0, "score": 0, "over": False}


def penalty_kick(game, direction):
    """Take one kick. Returns (outcome, keeper direction); outcome is goal, saved or wide."""
    keeper = random.choice(list(PK_DIRS))
    if random.random() < 0.1:
        outcome = "wide"
    elif keeper == direction:
        outcome = "saved"
    else:
        outcome = "goal"
        game["score"] += 1
    game["round"] += 1
    game["over"] = game["round"] >= PK_ROUNDS
    return outcome, keeper


def penalty_verdict(score):
    if score == PK_ROUNDS:
        return "🏆 Flawless!"
    if score >= 3:
        return "👏 Solid shooting."
    return "🧤 The keeper had your number."


# ---------------------------------------------------------------- hangman
_WORDS = {
    "Sport": ["football", "basketball", "cricket", "badminton", "volleyball", "athletics", "gymnastics", "swimming"],
    "Football": ["offside", "penalty", "corner", "goalkeeper", "striker", "midfielder", "hat trick", "free kick"],
    "Equipment": ["racket", "shuttlecock", "javelin", "helmet", "wicket", "puck", "surfboard", "gloves"],
}
MAX_WRONG = 6
HANG_ART = [
    " +---+\n |   |\n %s   |\n%s  |\n%s  |\n     |\n=======" % parts
    for parts in [
        (" ", "   ", "   "), ("O", "   ", "   "), ("O", " | ", "   "), ("O", "/| ", "   "),
        ("O", "/|\\", "   "), ("O", "/|\\", "/  "), ("O", "/|\\", "/ \\"),
    ]
]


def new_hangman():
    category = random.choice(list(_WORDS))
    return {"cat": category, "word": random.choice(_WORDS[category]), "guessed": set(), "wrong": 0}


def hangman_status(game):
    if game["wrong"] >= MAX_WRONG:
        return "lost"
    if all(c in game["guessed"] for c in game["word"] if c.isalpha()):
        return "won"
    return "playing"


def hangman_guess(game, letter):
    if letter in game["guessed"] or hangman_status(game) != "playing":
        return
    game["guessed"].add(letter)
    if letter not in game["word"]:
        game["wrong"] += 1


def hangman_masked(game, reveal=False):
    return " ".join(c.upper() if reveal or c in game["guessed"] or not c.isalpha() else "_" for c in game["word"])
