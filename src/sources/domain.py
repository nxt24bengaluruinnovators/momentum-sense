"""Domain vocabulary for live sources: who the competitors are, where the metros are, what an offer sounds like."""

# Brand keys match data/reference/competitors/profiles.json exactly.
COMPETITOR_ALIASES = {
    "Starbucks India": ["starbucks india", "starbucks", "tata starbucks", "sbux", "स्टारबक्स"],
    "Cafe Coffee Day": ["cafe coffee day", "café coffee day", "coffee day", "ccd", "सीसीडी", "कैफे कॉफी डे"],
    "Third Wave Coffee": ["third wave coffee", "third wave", "thirdwave", "twc"],
    "Chaayos": ["chaayos", "चायोस"],
    "Chai Sutta Bar": ["chai sutta bar", "chai sutta", "चाय सुट्टा बार"],
    "Zepto Cafe": ["zepto cafe", "zepto café", "zeptocafe", "ज़ेप्टो कैफे"],
    "Chai Point": ["chai point", "chaipoint", "चाय पॉइंट"],
}

METROS = ["Delhi NCR", "Mumbai", "Bengaluru", "Hyderabad", "Chennai", "Pune", "Kolkata", "Ahmedabad"]
METRO_ALIASES = {
    "Delhi NCR": ["delhi ncr", "delhi", "new delhi", "ncr", "gurgaon", "gurugram", "noida", "ghaziabad", "faridabad", "दिल्ली"],
    "Mumbai": ["mumbai", "bombay", "navi mumbai", "thane", "मुंबई"],
    "Bengaluru": ["bengaluru", "bangalore", "blr", "बेंगलुरु"],
    "Hyderabad": ["hyderabad", "secunderabad", "hyd", "हैदराबाद"],
    "Chennai": ["chennai", "madras", "चेन्नई"],
    "Pune": ["pune", "pimpri", "पुणे"],
    "Kolkata": ["kolkata", "calcutta", "कोलकाता"],
    "Ahmedabad": ["ahmedabad", "amdavad", "अहमदाबाद"],
}

DEFAULT_WATCH_TOPICS = ["coffee offer", "chai offer", "cafe discount", "coffee loyalty", "bogo coffee"]

OFFER_WORDS = ["offer", "off", "discount", "bogo", "buy 1 get 1", "buy one get one", "free", "cashback", "points",
               "stars", "double", "2x", "3x", "deal", "sale", "flat", "coupon", "code", "loyalty", "rewards",
               "membership", "subscription", "combo", "launch", "new menu", "ऑफर", "छूट", "मुफ्त"]

DEFAULT_COMPETITOR_DOMAINS = ["starbucks.in", "tatastarbucks.com", "cafecoffeeday.com", "thirdwavecoffee.in",
                              "chaayos.com", "chaisuttabar.com", "zeptonow.com", "chaipoint.com"]

HINGLISH_WORDS = {"hai", "hain", "ka", "ki", "ke", "aur", "nahi", "abhi", "kya", "yaar", "bhai", "mein", "pe",
                  "wala", "wali", "sirf", "milega", "mil", "raha", "rahi", "chalo", "dost", "kal", "aaj", "bahut"}
