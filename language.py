"""Languages. Turns Hindi, Tamil and their romanised forms into words the parser knows,
and words the common replies in the language the user is writing in.

It is a fixed word list, not a translator. A word it does not know passes through unchanged,
and a reply without a phrase here stays in English.
"""

import re

from nlu import ABSENT, SPELLINGS, VOCAB

NAMES = {"en": "English", "hi": "Hindi", "ta": "Tamil", "hinglish": "Hinglish", "tanglish": "Tanglish"}  # fmt: skip

HINDI = {
    "नमस्ते": "hello", "मुझे": "", "हमें": "", "कुछ": "something", "चाहिए": "want", "चाहिये": "want",
    "शाकाहारी": "veg", "मांसाहारी": "nonveg", "जैन": "jain", "तीखा": "spicy", "मसालेदार": "spicy",
    "मीठा": "something sweet", "सस्ता": "cheap", "जल्दी": "fast", "खाना": "food", "डोसा": "dosa",
    "मसाला": "masala", "इडली": "idli", "बिरयानी": "biryani", "पनीर": "paneer", "चावल": "rice",
    "चिकन": "chicken", "पानी पूरी": "pani puri", "मिनट": "min", "रुपये": "rupees", "रुपए": "rupees",
    "के अंदर": "ke andar", "से कम": "ke andar", "हाँ": "yes", "हां": "yes", "नहीं": "no", "मत": "mat",
    "ऑर्डर": "order", "कैंसल": "cancel", "रद्द": "cancel", "एलर्जी": "allergy", "मूंगफली": "peanut",
    "मूँगफली": "peanut", "दूध": "milk", "डालो": "add", "जोड़ो": "add", "जोड़ दो": "add", "दिखाओ": "show",
    "एक": "one", "दो": "two", "तीन": "three", "मेरा": "my", "कहाँ है": "where is", "और": "and",
    "लेकिन": "but", "करो": "karo", "करना": "karo", "पहला": "first", "दूसरा": "second", "में": "in",
    "से": "se", "है": "", "हैं": "", "का": "", "की": "", "को": "", "कार्ट": "cart",
}  # fmt: skip
TAMIL = {
    "வணக்கம்": "hello", "எனக்கு": "", "சாப்பாடு": "food", "உணவு": "food", "வேண்டும்": "want",
    "காரமான": "spicy", "காரமாக": "spicy", "காரம்": "spicy", "இனிப்பு": "something sweet", "சைவ": "veg", "சைவம்": "veg",
    "அசைவ": "nonveg", "அசைவம்": "nonveg", "ஜெயின்": "jain", "தோசை": "dosa", "மசாலா": "masala",
    "இட்லி": "idli", "பிரியாணி": "biryani", "வேர்க்கடலை": "peanut", "பால்": "milk", "முட்டை": "egg",
    "அலர்ஜி": "allergy", "ஒவ்வாமை": "allergy", "நிமிடங்களில்": "min", "நிமிடத்தில்": "min", "நிமிடத்துக்குள்": "min",
    "ரூபாய்க்குள்": "ke andar", "ரூபாய்க்கு கீழ்": "ke andar", "க்குள்": " ke andar", "ஆம்": "yes", "ஆமாம்": "yes", "ஆமா": "yes",
    "இல்லை": "no", "ஆர்டர்": "order", "ரத்து": "cancel", "சேர்க்கவும்": "add", "சேர்": "add",
    "ஒரு": "one", "இரண்டு": "two", "மூன்று": "three", "சீக்கிரம்": "fast", "ஏதாவது": "something",
    "முதல்": "first", "இரண்டாவது": "second", "காட்டு": "show", "ஆனால்": "but", "செய்யாதே": "mat karo",
}  # fmt: skip
TANGLISH = {
    "enakku": "", "enaku": "", "namakku": "", "venum": "want", "vennum": "want", "venuma": "want",
    "kulla": "ke andar", "ulla": "ke andar", "sapadu": "food", "saapadu": "food", "sappadu": "food",
    "pasikkudhu": "i'm hungry", "pasikuthu": "i'm hungry", "pasikkuthu": "i'm hungry", "pasikudhu": "i'm hungry",
    "sapdalaam": "should i eat", "sapdalam": "should i eat", "sapadalam": "should i eat", "sapadalaam": "should i eat", "saapdalaam": "should i eat", "enna": "what",
    "rendu": "two", "onnu": "one", "oru": "one", "moonu": "three", "naalu": "four", "kaaram": "spicy",
    "kaaramana": "spicy", "karam": "spicy", "seekiram": "fast", "seekram": "fast", "aama": "yes", "aamaam": "yes",
    "yedhavadhu": "something", "edhavadhu": "something", "konjam": "", "irukku": "", "dhaan": "", "podhum": "is enough", "romba": "",
    "saivam": "veg", "asaivam": "nonveg", "kaatu": "show", "kaattu": "show", "vera": "another", "aana": "but",
}  # fmt: skip
HINGLISH = {
    "suggest karo": "suggest", "suggest kar do": "suggest", "batao": "suggest", "dikha do": "show",
    "add karo": "add", "add kar do": "add", "daal do": "add", "dal do": "add", "lekin": "but", "magar": "but",
    "mat karna": "mat karo", "bhook lagi hai": "i'm hungry", "bhookh lagi hai": "i'm hungry",
    "kya khau": "what should i eat", "kya khaun": "what should i eat", "kya khaye": "what should i eat",
    "aap choose karo": "pick one for me", "tum choose karo": "pick one for me", "khud choose karo": "pick one for me",
    "tum hi choose karo": "pick one for me", "se allergy hai": "se allergy", "chalega": "is okay",
}  # fmt: skip
SHORT = {
    "smth": "something", "sth": "something", "n": "and", "pls": "please", "plz": "please",
    "gimme": "give me", "wanna": "want to", "u": "you", "thx": "thanks",
}  # fmt: skip
# A form of address at the start of a message is not a person to order for.
ADDRESS = re.compile(r"^\s*(?:hey |hi )?(?:bro|bhai|bhaiya|yaar|boss|machan|machi|da|dude|anna|akka)\b[ ,!]*", re.I)
# Words that are only ever romanised Hindi or Tamil.
HINGLISH_WORDS = set("kuch andar karo kardo chahiye mujhe teekha tikha khana lekin magar mat nahi nahin haan hai kya sasta mera aur bhook jaldi batao dikhao dikha dal daal chalega meetha wala bhai yaar karna kar".split()) - {"dal", "daal"}  # fmt: skip
TANGLISH_WORDS = set(TANGLISH) | {"neeye", "pannu", "pannunga", "pannava", "panna", "pannadha", "pannadhe", "vendam", "vendaam", "illa", "machan"}  # fmt: skip
TANGLISH_WORDS -= {"karam", "aana"}

# Real words one letter away from a dish word. They are never corrected.
KEEP = set("better friend friends fresh first field child chill chilly paper plate place price please spice spicy rise ride rides fries tried bill bills bell tall ball chick checking grill grilled bowls frying salary salads button mutton police cold coconut butler potter root rolled rollo chana sprout special healthy regular large combo coastal masks mask brown crabs veggie".split())  # fmt: skip
LONG = sorted(w for w in VOCAB - ABSENT if len(w) >= 5)  # Never "corrected" to food nobody sells here.


def near(a, b):
    """True when one insertion, deletion, substitution or adjacent swap turns a into b."""
    if abs(len(a) - len(b)) > 1:
        return False
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    if len(a) == len(b):
        return a[i + 1 :] == b[i + 1 :] or (
            a[i : i + 2] == b[i : i + 2][::-1] and a[i + 2 :] == b[i + 2 :]
        )
    long, short = (a, b) if len(a) > len(b) else (b, a)
    return long[i + 1 :] == short[i:]


def spelled(word):
    """Fix one slip in a dish word: "masla" is masala. Anything uncertain is left alone."""
    w = word.lower()
    if len(w) < 5 or w in VOCAB or w in KEEP or w in SPELLINGS or not w.isascii():
        return word
    if any(w.removesuffix(e) in VOCAB for e in ("s", "es")):
        return word
    hits = [v for v in LONG if v[0] == w[0] and near(w, v)]
    return hits[0] if len(hits) == 1 else word


def detect(text):
    """The language of this message, or "" when it is too short to tell."""
    if re.search(r"[\u0900-\u097f]", text):
        return "hi"
    if re.search(r"[\u0b80-\u0bff]", text):
        return "ta"
    words = re.findall(r"[a-z']+", text.lower())
    tamil = sum(w in TANGLISH_WORDS for w in words)
    hindi = sum(w in HINGLISH_WORDS for w in words)
    if tamil or hindi:
        return "tanglish" if tamil >= hindi else "hinglish"
    return "en" if len(words) >= 3 else ""


def swap(text, table, edge=True):
    for k in sorted(table, key=len, reverse=True):
        pattern = rf"\b{re.escape(k)}\b" if edge else re.escape(k)
        text = re.sub(pattern, " " + table[k] + " " if not edge else table[k], text, flags=re.I)
    return text


def english(text):
    """The same request in words the parser knows. English passes through, bar small typos."""
    lang = detect(text)
    t = ADDRESS.sub("", text) or text
    if lang == "ta":
        # "peanut vendaam, allergy" states an allergy. Without that word it is a wish.
        said = re.search(r"அலர்ஜி|ஒவ்வாமை", t)
        t = re.sub(r"(\S+)\s+வேண்டாம்", r"\1 allergy" if said else r"no \1", t)
        t = re.sub(r"அலர்ஜி|ஒவ்வாமை", "", t) if "allergy" in t else t
        t = swap(t, TAMIL, edge=False)
    elif lang == "hi":
        t = re.sub(r"(\S+)\s+नहीं\s+चाहिए", r"no \1", t)
        t = re.sub(r"(\S+)\s+से\s+एलर्जी", r"\1 allergy", t)
        t = swap(t, HINDI, edge=False)
    elif lang == "tanglish":
        t = re.sub(r"\bcancel (?:pannadha|pannadhe|panna ?(?:vendam|vendaam|dhe|dha))\b", "don't cancel", t, flags=re.I)  # fmt: skip
        t = re.sub(r"\b(?:neeye|neengale|nee) (?:choose|select|sollu|pick)(?: pannu| pannunga)?\b", "pick one for me", t, flags=re.I)  # fmt: skip
        t = re.sub(r"\b(\w+) (?:vendam|vendaam)\b", r"no \1", t, flags=re.I)
        t = re.sub(r"\b(add|order|cancel|show|suggest|choose|remove) (?:pannu|pannunga|pannava|panna)\b", r"\1", t, flags=re.I)  # fmt: skip
        t = swap(t, TANGLISH)
    t = re.sub(r"\bdo (?=(?:kar ?do|kar dijiye|karo)\b)", "make it 2 ", t, flags=re.I)  # "do kar do"
    t = re.sub(r"(make it 2) (?:kar ?do|kar dijiye|karo)\b", r"\1", t, flags=re.I)
    if lang in ("tanglish", "hinglish"):
        t = re.sub(r"\bquantity (?:ko )?do\b", "make it two", t, flags=re.I)
        t = re.sub(r"\bmake it two kar do\b", "make it two", swap(t, HINGLISH), flags=re.I)
        t = re.sub(r"^ha+n\b", "yes", t.strip(), flags=re.I)
    if lang in ("hi", "ta"):
        t = re.sub(r"[।]", ".", t)
        t = re.sub(r"(\d+)\s+min\s+in\b", r"within \1 min", t)
    t = swap(t, SHORT)
    t = re.sub(r"[A-Za-z']+", lambda m: spelled(m[0]), t)
    return re.sub(r"\s+([,.!?])", r"\1", re.sub(r"\s+", " ", t)).strip(" ,") or text


SWITCH = re.compile(
    r"^(?:please |can you |could you )*(?:(?:reply|talk|speak|answer|respond|tell me|switch|say it|say that)(?: to me)? (?:in |to )?)?(?:in )?"
    r"(english|hindi|tamil|hinglish|tanglish)(?: (?:mein|me|la|il))?(?: (?:batao|bolo|sollu|pesu|please|baat karo))*[.!? ]*$",
    re.I,
)


def switch(text):
    """The language asked for in "Hindi mein batao", or None."""
    m = SWITCH.match(text.strip())
    return next((k for k, v in NAMES.items() if v.lower() == m[1].lower()), None) if m else None


DIET = {
    "hi": {"veg": "शाकाहारी", "nonveg": "मांसाहारी", "egg": "अंडे वाला"},
    "ta": {"veg": "சைவம்", "nonveg": "அசைவம்", "egg": "முட்டை உள்ளது"},
}
FOOD = {
    "hi": {"peanut": "मूंगफली", "dairy": "दूध", "egg": "अंडा", "gluten": "ग्लूटेन", "soy": "सोया", "tree_nut": "मेवे", "shellfish": "झींगा"},
    "ta": {"peanut": "வேர்க்கடலை", "dairy": "பால்", "egg": "முட்டை", "gluten": "குளூட்டன்", "soy": "சோயா", "tree_nut": "பருப்பு வகைகள்", "shellfish": "இறால் வகை"},
}  # fmt: skip
# Facts are filled in by the app. Dish and restaurant names stay as the menu writes them.
SAY = {
    "pick": {
        "hi": "{name} ({restaurant}) ₹{price} का है। यह {diet} है{spicy} और लगभग {eta} मिनट में आ सकता है। क्या इसे कार्ट में डालूँ?",
        "ta": "{name} ({restaurant}). விலை ₹{price}. இது {diet}{spicy}. சுமார் {eta} நிமிடத்தில் வரும். இதைச் சேர்க்கவா?",
        "hinglish": "{name} {restaurant} se ₹{price} ka hai{spicy}. Lagbhag {eta} min mein aa jayega. Cart mein daalun?",
        "tanglish": "{name}, {restaurant}-la ₹{price} dhaan{spicy}. Sumaar {eta} minutes-la varum. Cart-la add pannava?",
    },
    "spicy": {"hi": ", तीखा है", "ta": ", காரமாக இருக்கும்", "hinglish": " aur spicy bhi hai", "tanglish": ", kaaram-aa irukkum"},
    "list": {
        "hi": "ये विकल्प मिले:\n{rows}\nकौन सा चाहिए?",
        "ta": "இவை கிடைக்கின்றன:\n{rows}\nஎது வேண்டும்?",
        "hinglish": "Ye options mile:\n{rows}\nKaunsa chahiye?",
        "tanglish": "Idhellaam irukku:\n{rows}\nEdhu venum?",
    },
    "cart": {
        "hi": "कार्ट {cart}: {lines}। कुल ₹{total}। तैयार हों तो checkout कहें।",
        "ta": "கார்ட் {cart}: {lines}. மொத்தம் ₹{total}. தயாரானால் checkout சொல்லுங்கள்.",
        "hinglish": "Cart {cart}: {lines}. Total ₹{total} hai. Ready ho toh checkout bolo.",
        "tanglish": "Cart {cart}: {lines}. Total ₹{total}. Ready-na checkout sollunga.",
    },
    "preview": {
        "hi": "{lines}। कुल ₹{total}, {address} पर। भुगतान सिर्फ़ डेमो है। ऑर्डर करने के लिए yes या हाँ कहें।",
        "ta": "{lines}. மொத்தம் ₹{total}, முகவரி {address}. இது டெமோ கட்டணம். ஆர்டர் செய்ய yes அல்லது ஆம் சொல்லுங்கள்.",
        "hinglish": "{lines} ka total ₹{total} hai, {address} par. Payment sirf demo hai. Order karna hai toh yes bolo.",
        "tanglish": "{lines}, total ₹{total}, {address}-ku. Payment demo dhaan. Order panna yes sollunga.",
    },
    "active": {
        "hi": "ठीक है, आपका ऑर्डर चालू है।", "ta": "சரி, உங்கள் ஆர்டர் அப்படியே உள்ளது.",
        "hinglish": "Theek hai, order active hai.", "tanglish": "Sari, order active-aa irukku.",
    },
    "kept": {
        "hi": "ठीक है, मैंने कुछ नहीं बदला।", "ta": "சரி, எதையும் மாற்றவில்லை.",
        "hinglish": "Theek hai, kuch change nahi kiya.", "tanglish": "Sari, edhuvum maathala.",
    },
    "conflict": {
        "hi": "{name} में {what} है, इसलिए इसे नहीं जोड़ूँगा। कोई और विकल्प देखें?",
        "ta": "{name} இல் {what} உள்ளது, அதனால் சேர்க்க மாட்டேன். வேறு உணவு பார்க்கலாமா?",
        "hinglish": "{name} mein {what} hai, isliye add nahi karunga. Kuch aur dekhein?",
        "tanglish": "{name}-la {what} irukku, adhanaala add panna maaten. Vera edhavadhu paakalaama?",
    },
    "hungry": {
        "hi": "कुछ हल्का चाहिए या पूरा खाना? आस-पास देखता हूँ।", "ta": "சின்ன ஸ்நாக் வேண்டுமா, முழு சாப்பாடா? அருகில் பார்க்கிறேன்.",
        "hinglish": "Quick snack chahiye ya full meal? Nearby options dekhte hain.", "tanglish": "Quick snack venuma, illa full meal-a? Nearby options paakalam.",
    },
    "greet": {
        "hi": "नमस्ते! आज क्या खाने का मन है?", "ta": "வணக்கம்! இன்று என்ன சாப்பிடலாம்?",
        "hinglish": "Hey! Aaj kya khane ka mann hai?", "tanglish": "Hey! Innaikku enna sapdalaam?",
    },
    "placed": {
        "hi": "ऑर्डर {id} हो गया। कुल ₹{total}, लगभग {eta} मिनट। भुगतान सिर्फ़ डेमो है।",
        "ta": "ஆர்டர் {id} உறுதி. மொத்தம் ₹{total}, சுமார் {eta} நிமிடம். இது டெமோ கட்டணம்.",
        "hinglish": "Order {id} place ho gaya. Total ₹{total}, lagbhag {eta} min. Payment sirf demo hai.",
        "tanglish": "Order {id} place aayiduchu. Total ₹{total}, sumaar {eta} minutes. Payment demo dhaan.",
    },
    "none": {
        "hi": "इन शर्तों में कुछ नहीं मिला। कौन सी शर्त बदलें?", "ta": "இந்த நிபந்தனைகளில் எதுவும் கிடைக்கவில்லை. எதை மாற்றலாம்?",
        "hinglish": "In limits mein kuch nahi mila. Kaunsi limit badlein?", "tanglish": "Indha limits-la edhuvum illa. Edha maathalaam?",
    },
}  # fmt: skip


def say(kind, lang, facts):
    """The reply in another language, or None when there is no phrase for it."""
    phrase = SAY.get(kind, {}).get(lang)
    if not phrase:
        return None
    f = {k: str(v) for k, v in facts.items()}
    f["spicy"] = SAY["spicy"][lang] if facts.get("spicy") else ""
    if "diet" in f:
        f["diet"] = DIET.get(lang, {}).get(f["diet"], f["diet"])
    if "what" in f:
        f["what"] = FOOD.get(lang, {}).get(f["what"], f["what"].replace("_", " "))
    return phrase.format_map(f)
