"""A keyword net under the interpreters: the big objection and question topics in Roman, Devanagari and mixed speech, for a remark the parsers, the Q&A bank, the language
model and Samvaad all left as OTHER. Built from the real concerns of the training calls (sim.concerns lists what was missed). It is only ever asked about a remark
that nothing else understood, so a plain answer to the current question never gets here; each rule needs words that are about the topic, not a bare "nahi".

read(text) -> ("objection", <objection type>) | ("question", <Q&A bank id>) | None
"""
import re

from voice_agent.nlu.parsers import normalize

_R = lambda p: re.compile(p, re.I)  # noqa: E731

RULES: list[tuple[re.Pattern, str, str]] = [  # (pattern, kind, topic or bank id): the first that matches wins
    (_R(r"\b(interest|intrest)\s+(nahi|nhi)|(nahi|nhi)\s+(chahiye|chahie|karwana|karwani|lagwana|lagwani)|\bcancel\b|requirement\s+(nahi|nhi)|plan\s+(nahi|nhi)|"
        r"(नहीं|नही)\s+(चाहिए|चाहिये|करवाना|करवानी|लगवाना|लगवानी)|प्लान\s+(नहीं|नही)|(नहीं|नही)\s+है\s+(कोई\s+)?(प्लान|रिक्वायरमेंट)|दिलचस्पी\s+नहीं|रुचि\s+नहीं|इंटरेस्ट\s+(नहीं|नही)"),
     "objection", "not_interested"),
    (_R(r"\b(mehenga|mehnga|mahanga|costly|expensive)\b|महंगा|महँगा|महंगी|bahut\s+paisa|zyada\s+paisa|ज्यादा\s+पैसा|बहुत\s+पैसा"), "objection", "price"),
    (_R(r"surya\s+ghar|सूर्य\s+घर|pm\s+surya"), "question", "pm_surya_ghar"),
    (_R(r"(subsidy|sabsidy|सब्सिडी).{0,30}(kitni|kitna|amount|कितनी|कितना|कितने)|(kitni|kitna|कितनी|कितना).{0,30}(subsidy|sabsidy|सब्सिडी)"), "question", "subsidy_amount"),
    (_R(r"subsidy|sabsidy|सब्सिडी|sarkari\s+(yojana|madad|scheme)|सरकारी\s+(योजना|मदद|स्कीम)"), "question", "subsidy_steps"),
    (_R(r"\b(cost|costing|price|kharcha|kharch|kimat|kitne\s+ka|rate|estimate|quotation)\b|कीमत|खर्च|कितना\s+(लगेगा|लगता|पैसा|पड़ेगा)|कितने\s+का|दाम|कॉस्ट|प्राइस|"
        r"kitna\s+(lagega|lagta|padega|paisa|kharcha|kharch)|kitne\s+(paise|rupaye)"), "question", "price_total"),
    (_R(r"\b(chhaya|shadow|shaadow)\b|छाया|शैडो|\bped\b|पेड़|saamne\s+(building|wali|ghar)|सामने\s+(बिल्डिंग|वाली|घर)"), "question", "shadow_issue"),
    (_R(r"baarish|barish|बारिश|monsoon|मानसून|\bole\b|ओले|toofan|तूफान|aandhi|आंधी|lightning"), "objection", "monsoon"),
    (_R(r"maintenance|मेंटेनेंस|रखरखाव|\bsaaf\b|सफाई|dhool|धूल|repair|मरम्मत"), "objection", "maintenance"),
    (_R(r"\b(chhat|chhath|roof|terrace|lentor|lanter|tin)\b.{0,30}\b(kamzor|weak|chhoti|chhota|leak|tapak\w*|pani|bojh|weight|purani|puraani)\b|"
        r"छत.{0,30}(कमज़ोर|कमजोर|छोटी|छोटा|टपक\w*|पानी|वज़न|वजन|बोझ|पुरानी)|\bleak\b|tapakti|टपक|\bfloor\b|मंजिल|dhone|धोने"), "objection", "roof_safety"),
    (_R(r"kilowatt|\bkw\b|\bkv\b|\bkva\b|किलोवाट|\bwatt\w*|वाट\b|panel\s+(kitne|kitna|lag)|कितने\s+पैनल|capacity|क्षमता|\bac\b.{0,20}(chal|चल)|\bac\b|एसी|"
        r"unit\w*.{0,20}(generate|banega|banti|banenge)|यूनिट.{0,20}(बनेगी|बनती|जनरेट)"), "question", "system_size"),
    (_R(r"(kitna|kitne|kab\s+tak).{0,20}(install|lagne|lag\s+jayega|lag\s+jaega|ho\s+jayega)|install\w*\s+(hone|ho\s+jayega|kitne)|कितने\s+दिन|kitne\s+din|"
        r"कब\s+तक\s+(लग|हो|इंस्टॉल)|कितना\s+(समय|टाइम)\s+(लगेगा|लगता)"), "question", "install_time"),
    (_R(r"number\s+(kahan|kisne)|नंबर\s+(कहां|कहाँ|किसने)|नम्बर\s+(कहां|कहाँ|किसने)|mera\s+number\s+kaise"), "question", "number_source"),
    (_R(r"kaun\s+si\s+company|कौन\s+सी\s+कंपनी|कौन\s+सी\s+कम्पनी|kaun\s+bol|कौन\s+बोल|company\s+(ka\s+naam|hai\s+kya|kya\s+hai)|कंपनी\s+(का\s+नाम|है\s+क्या)|"
        r"kahan\s+se\s+(baat|bol|call)|कहां\s+से\s+(बात|बोल|कॉल)|कहाँ\s+से\s+(बात|बोल|कॉल)|office\s+kahan|ऑफिस\s+कहां|website|वेबसाइट|aap\s+kaun"), "question", "company_background"),
    (_R(r"(visit|survey|विजिट|सर्वे).{0,20}(dena\s+padega|देना\s+पड़ेगा|देना\s+होगा|dena\s+hoga)|kuch\s+dena\s+padega|कुछ\s+देना\s+पड़ेगा"), "question", "visit_free"),
    (_R(r"(ghar|घर)\s+(aana|आना)\s+(zaroori|ज़रूरी|जरूरी)|aana\s+zaroori|visit\s+(zaroori|ज़रूरी|जरूरी)|विजिट\s+(ज़रूरी|जरूरी)|bina\s+visit|बिना\s+विजिट|phone\s+pe\s+hi\s+(bata|ho)"),
     "question", "visit_necessary"),
    (_R(r"(area|एरिया).{0,12}(naap|नाप)|naap\w*|नाप\w*|phase\s+connection.{0,15}(dekh|देख)|load\s+(kitna|कितना).{0,15}(dekh|देख)|(kya|क्या)\s+(kya\s+|क्या\s+)?(check|चेक)\s+(karenge|करेंगे|karoge|करोगे)"),
     "question", "visit_params"),
    (_R(r"(ek|एक)\s+(ghanta|घंटा|ghante|घंटे)|(kitna|कितना)\s+(time|टाइम|समय)\s+(lagega|लगेगा).{0,10}visit|visit.{0,15}(kitna\s+time|कितना\s+टाइम)|jaldi\s+ho\s+jayega|जल्दी\s+हो\s+जाएगा"),
     "question", "visit_duration"),
    (_R(r"(engineer|इंजीनियर|salesman|सेल्समैन|banda|बंदा|aadmi|आदमी)\s+(aayega|आएगा|aayenge|आएंगे)|aapke\s+company\s+ka\s+banda|कंपनी\s+का\s+बंदा|कौन\s+आएगा"), "question", "visit_who"),
    (_R(r"(main|mai|मैं)\s+(nahi|नहीं)\s+(rahunga|रहूंगा)|ghar\s+pe\s+(nahi|honge)|घर\s+पर\s+(नहीं|होंगे)|papa\s+ghar|पापा\s+घर"), "question", "home_presence"),
    (_R(r"(visit|survey|विजिट|सर्वे).{0,25}(free|फ्री|charge|चार्ज|paisa|paise|पैसा|पैसे|fees|फीस)|(free|फ्री).{0,15}(visit|है\s+क्या|hai\s+kya|hai)|charge\s+(lagega|hai|kya)|चार्ज\s+(लगेगा|है)"),
     "question", "visit_free"),
    (_R(r"visit\s+(mein|me|में)\s+kya|visit.{0,20}kya\s+(hoga|karenge|dekhenge)|kya\s+(dekhenge|karenge)\s*(aap)?|क्या\s+(देखेंगे|करेंगे)|survey\s+(kya|ke\s+liye)|roof\s+survey|"
        r"किस\s+चीज|kis\s+cheez|kaun\s+aayega|कौन\s+आएगा|kab\s+kab\s+(karayenge|aayenge)|kaise\s+karenge|कैसे\s+करेंगे|visit\s+(kaise|kya)"), "question", "visit_what"),
    (_R(r"aaye\s+hi\s+nahi|आए\s+ही\s+नहीं|(nahi|nhi)\s+(aaya|aaye|aayi)\b|(नहीं|नही)\s+(आया|आए|आई)\b|call\s+(nahi|nhi)|कॉल\s+(नहीं|नही)|accountability|negligence|नेगलिजेंस|"
        r"bharosa|भरोसा|fraud|dhokha|dhoka|धोखा|vishwas|विश्वास|pehle\s+bhi|पहले\s+भी|aane\s+wale\s+the|आने\s+वाले\s+थे|jhooth|झूठ|\bfake\b|kisne\s+(bola|kaha)|किसने\s+(बोला|कहा)"),
     "objection", "trust"),
    (_R(r"abhi\s+(nahi|nhi|toh\s+nahi)|अभी\s+(तो\s+)?(नहीं|नही)|baad\s+(mein|me)|बाद\s+(में|मे)|soch\s+(ke|kar|lete|raha|rahe)|सोच\s+(के|कर|लेते|रहा|रहे)|\blater\b|"
        r"time\s+(nahi|nhi)|टाइम\s+(नहीं|नही)|समय\s+(नहीं|नही)|\bbusy\b|व्यस्त|reschedule|रीशेड्यूल|kal\s+(nahi|nhi)|aaj\s+(nahi|nhi)|आज\s+(नहीं|नही)|कल\s+(नहीं|नही)|parso\s+(nahi|nhi)|bahar\s+hoon|बाहर\s+हूं|बाहर\s+हूँ"),
     "objection", "think_later"),
]


def read(text: str) -> tuple[str, str] | None:
    t = normalize(text or "")
    if not t:
        return None
    for pattern, kind, topic in RULES:
        if pattern.search(t):
            return kind, topic
    return None
