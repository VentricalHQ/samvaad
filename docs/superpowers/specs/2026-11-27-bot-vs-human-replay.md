# Bot against real human calls: replay of nine calls (2026-11-27)

Track A. Masked text only; the raw JSON is in `data/human_replay.json` (git-ignored). Tool: `python -m voice_agent.sim.humancalls`.

## What was done

Nine fresh tele-calls from the training corpus (Postgres, read-only, masked): the **best** three (Hot, a booked meeting, the highest pitch_sop_score),
**average** three (Moderate, near the median score, with detours) and **worst** three (Cold, not interested or dropped, 4 or more objections and
questions). Their customer turns were replayed against script **1.0.0** and script **3.0.0**:
- Parsers and the Q&A bank only, no model: free, deterministic. **This under-states the bot:** in a live call the interpreter reads what the parsers
  and the bank cannot (see finding 2).
- Each human answer goes to the question it answered (from the human agent's act just before it); a backchannel ("Hmm hmm", "Achha") is dropped, as the
  call's speech layer would; detours (objections, questions, intents) are spread through the call in the order the human customer raised them.
- Where the bot asks something the human customer was never asked, a cooperative customer gives the typical answer (counted as **diverged**).
  So "booked" below means "would book a cooperative customer", not a prediction.

## Per tier

| tier | who | turns to the end | questions | repeated asks | detours handled / given | FAQ misses | words per turn | booked |
|---|---|---|---|---|---|---|---|---|
| best | 1.0.0 | 16.3 | 10.3 | 4 | 3 / 11 | 0 | 20.7 | 2 of 3 |
| best | 3.0.0 | 14.3 | 9.0 | 4 | 2 / 8 | 0 | 15.8 | 2 of 3 |
| best | human | 67.7 | 9.3 | - | 14 / 14 | - | 10.7 | 3 of 3 |
| average | 1.0.0 | 9.0 | 4.7 | 2 | 2 / 6 | 0 | 23.1 | 1 of 3 |
| average | 3.0.0 | 11.3 | 7.7 | 2 | 1 / 7 | 0 | 16.3 | 2 of 3 |
| average | human | 31.3 | 1.0 | - | 10 / 10 | - | 11.0 | 1 of 3 |
| worst | 1.0.0 | 9.7 | 5.7 | 7 | 6 / 10 | 0 | 24.1 | 0 of 3 |
| worst | 3.0.0 | 12.7 | 8.7 | 6 | 8 / 15 | 0 | 16.0 | 1 of 3 |
| worst | human | 36.0 | 2.7 | - | 16 / 16 | - | 13.5 | 0 of 3 |

(Human "turns" are agent turns; human "booked" is the sheet's stage. The bot columns are over three calls each.)

### Best tier
- **Where the bot beats the human:** where it books, it does it in 16 bot turns against 59 agent turns, collecting the same facts (bill, meter, roof,
  property, location, slot). The human turns are short and full of echoes and rapport; the bot is faster but longer per turn.
- **Where the bot is worse:** words per turn (3.0.0: 15–17, 1.0.0: 21–24, humans: 11–14 averaged over the tier). Humans answer "what is your role" and
  "where are you calling from" in one line; the parsers-only bot turns them into a re-ask ("माफ़ कीजिए, ठीक से सुनाई नहीं दिया"), which sounds wrong to a
  customer who has just asked a question. In the 0904 call (a bad line, 10 detours, 85 agent turns) both scripts end as "Noisy line".

### Average tier
- **Beats the human:** 3.0.0 books two of the three in 15 bot turns (the human calls took 15 to 53 agent turns); 1.0.0 books one, and ends two as
  "No response" or "Handover" after 4 to 6 turns because it does not understand a hurry request and a "who is this" question.
- **Worse:** the "hurry" and "put me through" requests ("Madam abhi baat kara dijiye abhi kar lunga mai to", "Sunday ko possible hoga?") are not understood
  and get another question; price questions in Roman Hinglish ("kharcha kitna aayega", "estimate cost") are not matched by the bank.

### Worst tier
- **Beats the human:** the human calls here run 20 to 48 agent turns and end Call Later or Lost; the bot reaches a booking or a callback in 7 to 20 turns.
  In the longest call 3.0.0 handles 5 of 9 detours (1.0.0: 3 of 4 before it ended in a handover).
- **Worse:** the detours of this tier are questions about price, city coverage, warranty and trust, and several are not matched or are matched to the wrong
  topic (findings 2 and 3). A customer on rent ("Kiraaye mein thodi na lagwa diya jaayega") is not recognised at all.

## Findings

1. **Bugs the replay found, all fixed** (3d0010a and the commit after it, each with a test):
   - "nahi pata" at the timeline turn asked it again for ever (3.x scripts).
   - A "nahi," that starts a long answer ("Nahi, average toh ye hota hai na ki ab toh zyada aayega…") was taken as the answer no. At the meter question it
     ended a call as **"No Govt Meter"**.
   - "100 unit free" (electricity units) was taken as a bill of 100 rupees and ended the call as **"Bill Amount Insufficient"**.
   - "Ek second, awaaz nahi aa rahi, boliye" was a hold, and after a hold the bot said **nothing** to anything the customer said until it heard an answer
     (questions, "kya?" and refusals included). It is now a repeat request, and a customer on hold who asks, refuses or cannot hear is answered.
   - "baat kara dijiye" (put me through) is now a request for a person.
2. **Parser and bank recall is the main gap offline.** Of the 30 detours delivered to 3.0.0 (the human customers raised 40) the parsers and the bank handled 11; 1.0.0
   handled 11 of 27. Not matched:
   price and cost in Roman or mixed script ("kharcha aayega", "estimate cost", "visiting charge"), "where are you calling from / which city",
   "does your service cover X", "how big is a panel", "will you send a quotation", "will the consultant call". In production the interpreter covers
   these (one call, about 2 s), but each one the bank answers is a turn without the model. **Proposal for `platform-cc`:** Roman and Devanagari-transliteration
   phrasings for price_total, city_coverage, company_background, system_size, visit_free / visit_prep, and a topic for "send a quotation" if the KB has an answer.
3. **A wrong topic is worse than none.** "Yeh pata nahi kahan banati hai aap log…" (a trust worry about where panels are made) and a worry about other brands each got the AC answer. The bank
   matches on one shared product word. **Flow fix (mine, next):** a bank match needs two content words or a higher score, and never the same answer twice in a row
   for different questions; a customer who repeats the question after a wrong answer gets the question noted and the call goes on.
4. **A customer's question sounds like an unclear answer.** With no bank match the bot says "माफ़ कीजिए, ठीक से सुनाई नहीं दिया" and asks again. A reply with a
   question mark that matches nothing should be noted for the expert ("आपका सवाल note कर लिया, expert visit पर बताएँगे") and the call go on.
   **Flow fix (mine):** at a question mark with no match and no model, use `question_noted` + the return wording, not the re-ask.
5. **Renting.** One customer says the house is rented. The bot treats it as an unclear roof answer. The SOP has an ownership gate (No NOC / Roof Ownership
   Issue): recognise rent words (kiraaye, kiraya, rent, किराए) and ask the ownership question once, confirming before any disqualification. **Flow fix (mine).**
6. **Turn length.** Bot turns average 15–17 words in 3.0.0 (21–24 in 1.0.0), human agents 11–14. 3.0.0 is close to its 20-word target but still
   longer than the humans; the two-utterance turns (an echo plus a 10-word question) are the long ones. **Proposal for `platform-cc`:** trim the long variants
   of the questions asked after an echo.
7. **What the bot does better than the human in these calls:** one question per turn, no re-asking something already answered, a visit offered the moment the facts are in,
   and a callback that proposes a time. (I could not check from the corpus whether the human "Call Later" calls set a time.)

## What to change, and who

| change | who | kind |
|---|---|---|
| Roman / Devanagari phrasings for price, coverage, company, system size, quotation | platform-cc | content, minor |
| Trim the longest after-echo variants | platform-cc | content, patch |
| A bank match needs two content words; no same wrong answer twice | Track A | flow (flag) |
| A question mark with no match: note it and go on, not the re-ask | Track A | flow (flag) |
| Rent words: ask ownership, confirm before disqualifying | Track A | flow (flag) |
| The five fixes listed under finding 1 | Track A | done |

## Appendix: side by side, call by call

The human agent column is what the agent said after that customer turn. Text is the corpus's masked text.


## Best tier

### DIAc7568d5f7 — Hot, human outcome: Meeting Confirmed - Customer Home

Human call: 27 customer turns, 59 agent turns, 8 questions asked, 2 detours, 13.8 words per agent turn; facts the customer gave: bill, location, meter, property, roof, slot, timeline.

| metric | human | bot 1.0.0 | bot 3.0.0 |
|---|---|---|---|
| bot turns to the end | 59 | 15 | 16 |
| questions asked | 8 | 11 | 12 |
| repeated asks | - | 2 | 3 |
| detours handled / given | 2 / 2 | 0 / 2 | 0 / 2 |
| FAQ misses | - | 0 | 0 |
| fact groups collected | 7 | 5 | 6 |
| diverged questions | - | 4 | 3 |
| words per bot turn (max) | 13.8 | 21.8 (51) | 16.5 (23) |
| outcome | Meeting Confirmed - Customer Home | Meeting Scheduled | Meeting Scheduled |

| customer (masked) | human agent next | bot 1.0.0 | bot 3.0.0 |
|---|---|---|---|
| haan *[diverged]* |  | `intro` जी, मैं Pari बोल रही हूँ SolarSquare से। आपने solar के लिए enquiry की… | `intro` जी, मैं Pari बात कर रही हूँ SolarSquare से। आपकी solar की enquiry आई … |
| Ji. | Ji, toh iska na ek meeting hota hai sir, jisme aapko sara cheez aapko bataya jayega ki kaun se company ke pan… | `ask_open` और बताइए, आप solar के बारे में क्या सोच रहे हैं? | `pitch_visit` बढ़िया जी। पहली free visit में छत देखकर design बनता है।<br>`ask_bill` उसके लिए, महीने का बिल लगभग कितना आता है? |
| Toh aapka aapka kya role hai isme? *[question:what_next]* | Haan ji, hum meeting schedule karte hain sir, jo hamare sales person hain, solar expert hain, unke liye ji. H… | `pitch_short` आपकी जानकारी के लिए बता दूँ, हम installation से पहले दो फ्री विज़िट क…<br>`ask_permission` और क्या मैं कुछ बातें पूछ लूँ, ताकि visit की सही तैयारी हो सके? | `reask_prefix` माफ़ कीजिए, ठीक से सुनाई नहीं दिया,<br>`ask_bill_over_1500` सही रकम न पता हो तो चलेगा। बिल डेढ़ हज़ार से ज़्यादा आता है? |
| Bijli ka bill toh kaafi aata hai, kareeb 15,000 pe something. | Waise andaza kitna aata hai? Average bill kitna aata hai aapka? | `ask_bill` और आपका महीने का बिजली बिल roughly कितना आता है? | `ack_bill` अच्छा, पंद्रह हज़ार के आस-पास.<br>`ask_meter` और subsidy के paperwork के लिए, घर का सरकारी meter किसके नाम पर है? |
| Nahi, average toh ye hota hai na ki ab toh zyada aayega, aap 15-16,00… *[objection:roof_safety]* | Achha achha, is time pe 15-16,000 aur sardiyon mein aapka jo 8-9,000 kareeb mein aata hai? | `ack_bill` अच्छा, पंद्रह हज़ार के आस-पास.<br>`ask_meter` और आपके घर में सरकारी बिजली का meter लगा हुआ है, जो किसके नाम पर है? | `reask_prefix` जी, एक बार फिर पूछ लेती हूँ,<br>`ask_meter` मैं meter के बारे में पूछ रही थी, वो किसके नाम पर है? |
| Haan haan UP government ka hi hai. | Aur kis ka rahega. Aur aapka jo chhat hai, jahan pe abhi solar panel lagane ka plan kar rahe hain, woh jo are… | `ack_2` जी, ठीक है<br>`ask_roof_combo` छत पक्की है या टीन की, और लगभग कितनी बड़ी होगी? | `ack_1` हाँ जी<br>`ask_roof_combo` अब छत की बात, पक्की लेंटर वाली है या टीन की, और कितनी बड़ी? |
| Nahi, lenter ka hai. | Pura lenter ka hi hai. Aur ghar ki property meter aap hi ke naam pe hai abhi ya family members ke naam pe hai… | `ask_roof_area` और छत लगभग कितने गज की होगी? | `ack_roof` अच्छा, लेंटर वाली छत।<br>`ask_roof_area` छत लगभग कितनी बड़ी होगी, कितने गज की? |
| lanter ki hai, 400 sqft *[diverged]* |  | `ack_1` हाँ जी<br>`ask_property` आपका घर independent house है, या apartment या society में? | `ask_property` और घर independent है न, या apartment में? |
| Nahi, sir, mere hi naam pe hai. | Aap hi ke naam pe hai. Okay ji. Aur aapka ghar ka chhat ka size kitna hoga? Kitne square feet ka hoga sir ye? | `reask_prefix` माफ़ कीजिए, ठीक से सुनाई नहीं दिया,<br>`ask_property` आप अपने independent घर में रहते हैं, या apartment या society में? | `reask_prefix` माफ़ कीजिए, ठीक से सुनाई नहीं दिया,<br>`ask_property` आप अपने independent घर में रहते हैं, या apartment या society में? |
| 1000. | 1000 square feet hoga. Okay sir. | `skip_kind` कोई बात नहीं जी, यह expert visit पर देख लेंगे.<br>`ask_location` और आप किस शहर में हैं, pincode क्या है? | `skip_kind` कोई बात नहीं जी, यह expert visit पर देख लेंगे.<br>`ask_location` और सही team भेजने के लिए, शहर और pincode क्या है? |
| Na na na, sabse oonchi hai humari. | Right sir, theek hai ji. Toh aapke yahan pe aaj mil payenge dopahar mein ya shaam ko ya phir kal mil payenge … | `summary_before_slots` तो आपका bill लगभग पंद्रह हज़ार आता है, छत लेंटर वाली और लगभग चार सौ s…<br>`close_offer` तो मैं एक free visit रख देती हूँ। कल सुबह, दोपहर या शाम, कौन सा time … | `ack_city` अच्छा, Na से हैं आप!<br>`ask_timeline_finance` और कब तक लगवाने का सोचा है, EMI की जानकारी भी चाहिए? |
| Ye ye kal off hota hai, kabhi idhar udhar nikal jaye. | Hmm hmm. | `close_offer` चलिए, कल expert की visit रखते हैं। सुबह, दोपहर या शाम, आपको कब सही रह… | `close_offer` वो expert visit पर बता देंगे। पहली visit कल रख दूँ, सुबह, दोपहर या शा… |
| 9, 9:30 baje, 10 baje. | Achha, dopahar ka kuch possible ho sakta hai? Dopahar ka ya shaam ka? | `close_recap_3` ठीक है जी, मैंने कल शाम चार से छह वाला slot note कर लिया है. हमारी te…<br>`any_questions` जाने से पहले, कोई सवाल हो तो पूछ लीजिए? | `close_offer` पहली visit में छत देखेंगे, फिर expert समझाएँगे। कल रख दूँ, सुबह, दोपह… |
| shaam *[diverged]* |  | `goodbye` आपका समय देने के लिए धन्यवाद जी, आपका दिन शुभ हो! | `close_recap_3` ठीक है जी, कल शाम चार से छह note कर लिया।<br>`close_whatsapp` Team WhatsApp पर confirm करेगी, location वहीं भेज दीजिएगा। कुछ पूछना … |
| Toh 12 baje tak mil jao. | Theek hai, main 12-1 baje ka kara deta hoon. | - | `goodbye` आपका समय देने के लिए धन्यवाद जी, आपका दिन शुभ हो! |

### 0904121c-a1f — Hot, human outcome: Meeting Done - Customer Not Reachable

Human call: 53 customer turns, 85 agent turns, 18 questions asked, 10 detours, 8.3 words per agent turn; facts the customer gave: bill, location, property, roof, slot, timeline.

| metric | human | bot 1.0.0 | bot 3.0.0 |
|---|---|---|---|
| bot turns to the end | 85 | 17 | 11 |
| questions asked | 18 | 11 | 7 |
| repeated asks | - | 2 | 1 |
| detours handled / given | 10 / 10 | 2 / 7 | 1 / 4 |
| FAQ misses | - | 0 | 0 |
| fact groups collected | 6 | 1 | 1 |
| diverged questions | - | 1 | 1 |
| words per bot turn (max) | 8.3 | 18.8 (52) | 15.9 (21) |
| outcome | Meeting Done - Customer Not Reachable | Noisy line | Noisy line |

| customer (masked) | human agent next | bot 1.0.0 | bot 3.0.0 |
|---|---|---|---|
| Haan. | Residential. | `intro` जी, मैं Pari बोल रही हूँ SolarSquare से। आपने solar के लिए enquiry की… | `intro` जी, मैं Pari बात कर रही हूँ SolarSquare से। आपकी solar की enquiry आई … |
| Haan. Haan ji. | Ji good afternoon ma'[name] [name] baat kar rahi thi. Awaaz aa rahi hai? | `ask_open` और बताइए, आप solar के बारे में क्या सोच रहे हैं? | `pitch_visit` बढ़िया जी। पहली free visit में छत देखकर design बनता है।<br>`ask_bill` उसके लिए, महीने का बिल लगभग कितना आता है? |
| Ek second awaaz nahi aa rahi hai. Boliye. *[intent:hold]* | Solar ke liye plan kar rahe hain ma'[name]? Solar rooftop ke liye inquiry kiya tha kya aapne? | `pitch_short` आपकी जानकारी के लिए बता दूँ, हम installation से पहले दो फ्री विज़िट क…<br>`ask_permission` आपके घर के हिसाब से सही design बने, इसके लिए कुछ बातें पूछनी हैं। चार… | `ask_bill` महीने का बिजली बिल कितना आता है? |
| Achha do-dhai. [name] main bol raha kal kal ka nahi rakh sakte? | Rakh sakte hain sir. Abhi hai na? Kal ka bhi rakh sakte hain. But aaj kal ka bhi rakh sakte hain sir, aaj nah… | `ask_bill` और आपका महीने का बिजली बिल roughly कितना आता है? | `reask_prefix` माफ़ कीजिए, ठीक से सुनाई नहीं दिया,<br>`ask_bill_over_1500` सही रकम न पता हो तो चलेगा। बिल डेढ़ हज़ार से ज़्यादा आता है? |
| Ye saamne wali wohi hai kya ye? *[question:company_background]* | Solar Square. | `qa_tin_shed_roof` टीन की छत पर लगाना structure के type पर निर्भर करता है, और expert vis…<br>`ask_bill` और आपका average monthly बिजली का बिल roughly कितना आ जाता है? | `qa_tin_shed_roof` टीन की छत structure पर निर्भर है, expert visit पर देखकर बताएँगे.<br>`ask_meter` तो meter किसके नाम पर है? |
| mere naam par hai *[diverged]* |  | `reask_prefix` माफ़ कीजिए, ठीक से सुनाई नहीं दिया,<br>`ask_bill_over_1500` सही रकम न पता हो तो भी चलेगा। बस इतना बताइए, क्या बिल डेढ़ हज़ार से ज… | `ack_7` अच्छा<br>`ask_roof_combo` अब छत की बात, पक्की लेंटर वाली है या टीन की, और कितनी बड़ी? |
| Ye aap kahan se baat kar rahe hain? *[question:company_background]* | Solar Square Energy. | `skip_kind` कोई बात नहीं जी, यह expert visit पर देख लेंगे.<br>`ask_meter` और आपके घर का meter सरकारी है, किसके नाम पर है? | `reask_prefix` जी, एक बार फिर पूछ लेती हूँ,<br>`ask_roof_type` बस ये जानना था, छत सीमेंट की पक्की है या टीन की चादर वाली? |
| Kya matlab char kilowatt laga hua hai mere yahan three phase mein. | Sir fully constructed hai sir? | `ack_6` ठीक है जी<br>`ask_roof_combo` छत पक्की है या टीन की, और लगभग कितनी बड़ी होगी? | `skip_kind` ठीक है जी, इसे visit पर expert देख लेंगे.<br>`ask_roof_area` और छत लगभग कितने गज की होगी? |
| Kis jagah se? *[question:company_background]* | Indore. | `reask_prefix` जी, एक बार फिर पूछ लेती हूँ,<br>`ask_roof_type` बस ये जानना था, छत सीमेंट की पक्की है या टीन की चादर वाली? | `noisy_line_close` लगता है आवाज़ थोड़ी साफ़ नहीं आ रही। क्या मैं थोड़ी देर बाद call करूँ? |
| Haan. | Ghar constructed hai na poora? Ek minute. Aap se baat kara dijiye sir mereko. Sir fully constructed hai ghar,… | `skip_kind` ठीक है जी, इसे visit पर expert देख लेंगे.<br>`ask_roof_area` और छत लगभग कितने गज की होगी? | `callback_close` ठीक है जी, मैंने note कर लिया है और हमारी team आपसे संपर्क करेगी. धन्… |
| Ek minute. Kya karna hai? Kab kab? *[intent:hold]* | Aap bologe kabhi woh aapko jaankari de denge. | `hold_ok` जी ज़रूर, आराम से देख लीजिए, मैं line पर हूँ. | - |
| Haan. | Ghar constructed hai na poora? Ek minute. Aap se baat kara dijiye sir mereko. Sir fully constructed hai ghar,… | (nothing) | - |
| 1:30 baje se? *[intent:repeat]* | 2:30 baje tak, ek ghanta lagega. | `reask_prefix` माफ़ कीजिए, ठीक से सुनाई नहीं दिया,<br>`ask_roof_area` अंदाज़ा ही काफ़ी है, छत की लंबाई और चौड़ाई कितनी होगी? | - |
| Nahi nahi construction nahi chal raha. | Theek hai. RCC chhat hai concrete ka? | `skip_kind` कोई बात नहीं जी, यह expert visit पर देख लेंगे.<br>`ask_property` और घर independent है, या apartment में हैं? | - |
| Jaldi nahi pahuncha sakte aap? *[intent:hurry]* | [name] [name] [name] sir abhi bol ke. Aap ek baar address bataiye sir aapka kya hai uske according batati [na… | `noisy_line_close` लगता है आवाज़ थोड़ी साफ़ नहीं आ रही। क्या मैं थोड़ी देर बाद call करूँ? | - |
| Haan. | RCC chhat hai concrete ka? | `callback_close` ठीक है जी, मैंने note कर लिया है और हमारी team आपसे संपर्क करेगी. धन्… | - |

### DIA7a24b1577 — Hot, human outcome: Meeting Confirmed - Customer Home

Human call: 31 customer turns, 59 agent turns, 2 questions asked, 2 detours, 10.0 words per agent turn; facts the customer gave: bill, location, roof, timeline.

| metric | human | bot 1.0.0 | bot 3.0.0 |
|---|---|---|---|
| bot turns to the end | 59 | 17 | 16 |
| questions asked | 2 | 9 | 8 |
| repeated asks | - | 0 | 0 |
| detours handled / given | 2 / 2 | 1 / 2 | 1 / 2 |
| FAQ misses | - | 0 | 0 |
| fact groups collected | 4 | 6 | 6 |
| diverged questions | - | 8 | 6 |
| words per bot turn (max) | 10.0 | 21.5 (52) | 15.0 (23) |
| outcome | Meeting Confirmed - Customer Home | Meeting Scheduled | Meeting Scheduled |

| customer (masked) | human agent next | bot 1.0.0 | bot 3.0.0 |
|---|---|---|---|
| डे में भेज दीजिए एनी टाइम। दिन में भेजेंगे तो ज्यादा कंफर्टेबल होगा म… | दिन में किस टाइम पर? | `identity_again` Pankaj जी से बात हो सकती है? | `identity_again` Pankaj जी से बात हो सकती है? |
| haan *[diverged]* |  | `intro` जी, मैं Pari बोल रही हूँ SolarSquare से। आपने solar के लिए enquiry की… | `intro` जी, मैं Pari बात कर रही हूँ SolarSquare से। आपकी solar की enquiry आई … |
| कब कल? *[question:visit_free]* | हां हां। | `intro` जी, मैं SolarSquare से Pari, आपने solar के बारे में पूछा था. अभी दो म… | `intro` जी, मैं Pari, SolarSquare से। आपने घर पर solar के लिए पूछा था न? |
| यस। | ओके, तो कल आप मिल जाएंगे क्या? अवेलेबल रहेंगे घर पे अगर हम एक्सपर्ट और इंजीनियर को। | `intro` नमस्ते जी, Pari बोल रही हूँ SolarSquare से, solar enquiry के सिलसिले … | `intro` नमस्ते जी, Pari बोल रही हूँ SolarSquare से। आपने solar के लिए पूछा था… |
| ओके और आप मुझे कोटेशन भी भेज दीजिए फिर व्हाट्सएप पे एक बार अगर हो। *[question:visit_free]* | सर एक्चुअली कोटेशन के लिए ही कल सर वो आएंगे विजिट करने तो वो सारी चीजें आपको बताएंगे आपकी नीड के अकॉर्डिंग जो… | `rebuttal_competitor` जी, ज़रूर compare कीजिए. हमारा free design देखने के बाद आप आराम से तु…<br>`intro` मैं Pari, SolarSquare से, आपकी solar enquiry पर। अगर अभी सही समय नहीं… | `rebuttal_competitor` जी, ज़रूर compare कीजिए। बस हमारा free design भी देख लीजिए।<br>`intro` तो, आपने solar के बारे में enquiry की थी न? |
| haan *[diverged]* |  | `ask_open` और बताइए, आप solar के बारे में क्या सोच रहे हैं? | `pitch_visit` बढ़िया जी। पहली free visit में छत देखकर design बनता है।<br>`ask_bill` उसके लिए, महीने का बिल लगभग कितना आता है? |
| एवरेज मंथली बिल 5 से 6 हज़ार। तो मुझे तो 6 किलोवाट का चाहिए। | ओके फिर एरिया का थोड़ा सा इशू आ रहा है। कितना एरिया फिर आपका आरसीसी का होगा? बता सकते हैं मुझे थोड़ा? | `pitch_short` आपकी जानकारी के लिए बता दूँ, हम installation से पहले दो फ्री विज़िट क…<br>`ask_permission` और क्या मैं कुछ बातें पूछ लूँ, ताकि visit की सही तैयारी हो सके? | `ack_bill` अच्छा, पाँच हज़ार के आस-पास.<br>`ask_meter` और subsidy के paperwork के लिए, घर का सरकारी meter किसके नाम पर है? |
| mere naam par hai *[diverged]* |  | `ask_bill` और आपका महीने का बिजली बिल roughly कितना आता है? | `ack_negative` समझ सकती हूँ जी।<br>`ask_roof_combo` अब छत की बात, पक्की लेंटर वाली है या टीन की, और कितनी बड़ी? |
| आरसीसी के। यस। | कितना एरिया होगा आरसीसी के रूफ का? यहां पे 900 स्क्वायर फीट आपका मेंशन है। कितने गज का प्लॉट है वैसे आपका? | `ack_bill` अच्छा, पाँच हज़ार के आस-पास.<br>`ask_meter` और आपके घर में सरकारी बिजली का meter लगा हुआ है, जो किसके नाम पर है? | `ack_roof` अच्छा, लेंटर वाली छत।<br>`ask_roof_area` छत लगभग कितनी बड़ी होगी, कितने गज की? |
| lanter ki hai, 400 sqft *[diverged]* |  | `ack_1` हाँ जी<br>`ask_roof_combo` छत पक्की है या टीन की, और लगभग कितनी बड़ी होगी? | `ask_property` और घर independent है न, या apartment में? |
| independent house hai *[diverged]* |  | `ask_roof_area` और छत लगभग कितने गज की होगी? | `ack_8` जी<br>`ask_location` और सही team भेजने के लिए, शहर और pincode क्या है? |
| रजनी विहार। | रजनी विहार। रजनी विहार। | `ack_8` जी<br>`ask_property` आपका घर independent house है, या apartment या society में? | `ack_city` अच्छा, रजनी विहार से हैं आप!<br>`ask_timeline_finance` और कब तक लगवाने का सोचा है, EMI की जानकारी भी चाहिए? |
| यस मैम। | मैं बोल रही थी अगर कल हम अपने एक्सपर्ट को भेजते कोटेशन डिस्कस करने के लिए तो अवेलेबल रहेंगे क्या? | `ask_location` और आप किस शहर में हैं, pincode क्या है? | `close_offer` वो expert visit पर बता देंगे। पहली visit कल रख दूँ, सुबह, दोपहर या शा… |
| shaam *[diverged]* |  | `summary_before_slots` तो आपका bill लगभग पाँच हज़ार आता है, छत लेंटर वाली और लगभग चार सौ squ…<br>`close_offer` तो मैं एक free visit रख देती हूँ। कल सुबह, दोपहर या शाम, कौन सा time … | `close_recap_3` ठीक है जी, कल शाम चार से छह note कर लिया।<br>`close_whatsapp` Team WhatsApp पर confirm करेगी, location वहीं भेज दीजिएगा। कुछ पूछना … |
| हां तो मैम आरसीसी पे आप कितने किलोवाट का के लिए बता रहे हो मुझे? | ये आपका कितना एवरेज मंथली बिल आता होगा? | `close_recap_3` ठीक है जी, मैंने कल शाम चार से छह वाला slot note कर लिया है. हमारी te…<br>`any_questions` जाने से पहले, कोई सवाल हो तो पूछ लीजिए? | `goodbye` आपका समय देने के लिए धन्यवाद जी, आपका दिन शुभ हो! |
| हां तो मैम आरसीसी पे आप कितने किलोवाट का के लिए बता रहे हो मुझे? | ये आपका कितना एवरेज मंथली बिल आता होगा? | `goodbye` आपका समय देने के लिए धन्यवाद जी, आपका दिन शुभ हो! | - |

## Average tier

### DIA7453e9358 — Moderate, human outcome: DEV Scheduled

Human call: 17 customer turns, 26 agent turns, 1 questions asked, 3 detours, 11.2 words per agent turn; facts the customer gave: location, roof, timeline.

| metric | human | bot 1.0.0 | bot 3.0.0 |
|---|---|---|---|
| bot turns to the end | 26 | 17 | 15 |
| questions asked | 1 | 11 | 11 |
| repeated asks | - | 1 | 1 |
| detours handled / given | 3 / 3 | 2 / 3 | 1 / 3 |
| FAQ misses | - | 0 | 0 |
| fact groups collected | 3 | 6 | 6 |
| diverged questions | - | 7 | 5 |
| words per bot turn (max) | 11.2 | 23.0 (52) | 16.3 (23) |
| outcome | DEV Scheduled | Meeting Scheduled | Meeting Scheduled |

| customer (masked) | human agent next | bot 1.0.0 | bot 3.0.0 |
|---|---|---|---|
| बोल रहा हूं जी बताइए | नमस्कार सर मैं [name] बोल रहा हूं सोलर स्क्वायर से। सर आज शाम को आपकी मीटिंग शेड्यूल्ड है हमारे इंजीनियर के स… | `intro` जी, मैं Pari बोल रही हूँ SolarSquare से। आपने solar के लिए enquiry की… | `intro` जी, मैं Pari बात कर रही हूँ SolarSquare से। आपकी solar की enquiry आई … |
| सर एक बार बोल देंगे कॉल कर कर आने के लिए है ना? | हां हां वो कॉल करेंगे आपको आने से पहले वो आपको कॉल करेंगे। | `intro` मैं Pari, SolarSquare से, आपकी solar enquiry पर। अगर अभी सही समय नहीं… | `pitch_visit` बढ़िया जी। पहली free visit में छत देखकर design बनता है।<br>`ask_bill` उसके लिए, महीने का बिल लगभग कितना आता है? |
| 4:00 से 6:00 है ना? *[intent:repeat]* | हां सर 4:00 से 6:00। | `ask_callback_time` ठीक है जी, मैं आपको दोबारा कब call कर सकती हूँ? | `reask_prefix` माफ़ कीजिए, ठीक से सुनाई नहीं दिया,<br>`ask_bill_over_1500` सही रकम न पता हो तो चलेगा। बिल डेढ़ हज़ार से ज़्यादा आता है? |
| 3000 *[diverged]* |  | `ask_callback_time` ठीक है, तो किस time पर call करूँ आपको? | `ack_bill` अच्छा, तीन हज़ार के आस-पास.<br>`ask_meter` और subsidy के paperwork के लिए, घर का सरकारी meter किसके नाम पर है? |
| अब क्या है मेरा? *[question:what_next]* | आरसीसी लेंटर वाला सर छत है ना आपका टिन शेड गाटर पट्टी तो नहीं है ना? | `qa_loan_approval` Loan की approval eligibility पर निर्भर करती है, इसलिए पहले से कुछ पक्…<br>`intro` जी, मैं SolarSquare से Pari, आपने solar के बारे में पूछा था. अभी दो म… | `qa_loan_approval` Loan approval eligibility पर निर्भर है, terms expert visit पर बताएँगे.<br>`ask_meter` तो meter किसके नाम पर है? |
| mere naam par hai *[diverged]* |  | `ask_open` और बताइए, आप solar के बारे में क्या सोच रहे हैं? | `ack_8` जी<br>`ask_roof_combo` अब छत की बात, पक्की लेंटर वाली है या टीन की, और कितनी बड़ी? |
| विजिटिंग चार्ज वगैरह *[objection:price]* | नहीं नहीं कोई नहीं नहीं नहीं कोई विजिटिंग चार्ज नहीं है। फ्री ऑफ कॉस्ट मीटिंग रहती है सर। | `pitch_short` आपकी जानकारी के लिए बता दूँ, हम installation से पहले दो फ्री विज़िट क…<br>`ask_permission` आपके घर के हिसाब से सही design बने, इसके लिए कुछ बातें पूछनी हैं। चार… | `reask_prefix` जी, एक बार फिर पूछ लेती हूँ,<br>`ask_roof_type` बस ये जानना था, छत सीमेंट की पक्की है या टीन की चादर वाली? |
| नहीं नहीं नहीं। | ठीक है ठीक है। एंड सर आपका मीटर और प्रॉपर्टी आपके नाम पे है फादर मदर या आपकी वाइफ के नाम पे? | `ask_bill` और आपका महीने का बिजली बिल roughly कितना आता है? | `skip_kind` कोई बात नहीं जी, यह expert visit पर देख लेंगे.<br>`ask_roof_area` और छत लगभग कितने गज की होगी? |
| lanter ki hai, 400 sqft *[diverged]* |  | `ack_bill` अच्छा, तीन हज़ार के आस-पास.<br>`ask_meter` और आपके घर में सरकारी बिजली का meter लगा हुआ है, जो किसके नाम पर है? | `ack_1` हाँ जी<br>`ask_property` और घर independent है न, या apartment में? |
| independent house hai *[diverged]* |  | `ack_8` जी<br>`ask_roof_combo` छत पक्की है या टीन की, और लगभग कितनी बड़ी होगी? | `ask_location` और सही team भेजने के लिए, शहर और pincode क्या है? |
| हां लगभग रहूंगा मैं। | ठीक है। मतलब घर पे कोई भी रहे जो सिर्फ छत पर जाने का वो दे दे एक्सेस दे दे जिससे हमारे इंजीनियर जाके वहां पे … | `reask_prefix` माफ़ कीजिए, ठीक से सुनाई नहीं दिया,<br>`ask_roof_type` बस ये जानना था, छत सीमेंट की पक्की है या टीन की चादर वाली? | `ack_city` अच्छा, लगभग रहूंगा से हैं आप!<br>`ask_timeline_finance` और कब तक लगवाने का सोचा है, EMI की जानकारी भी चाहिए? |
| 4:00 से 6:00 तक तो रुक जाऊंगा। | हैं सर? | `say_back_roof_size` अच्छा, 400 square feet.<br>`ask_property` आपका घर independent house है, या apartment या society में? | `close_offer` वो expert visit पर बता देंगे। पहली visit कल रख दूँ, सुबह, दोपहर या शा… |
| shaam *[diverged]* |  | `ack_4` समझ गई<br>`ask_location` आप किस शहर में रहते हैं, और pincode क्या है? | `close_recap_3` ठीक है जी, कल शाम चार से छह note कर लिया।<br>`close_whatsapp` Team WhatsApp पर confirm करेगी, location वहीं भेज दीजिएगा। कुछ पूछना … |
| ठीक है। | सर ये कंफर्म हां सर बताइए। | `summary_before_slots` तो आपका bill लगभग तीन हज़ार आता है, छत लेंटर वाली और लगभग चार सौ squa…<br>`close_offer` तो मैं एक free visit रख देती हूँ। कल सुबह, दोपहर या शाम, कौन सा time … | `goodbye` आपका समय देने के लिए धन्यवाद जी, आपका दिन शुभ हो! |
| shaam *[diverged]* |  | `close_recap_3` ठीक है जी, मैंने कल शाम चार से छह वाला slot note कर लिया है. हमारी te…<br>`any_questions` जाने से पहले, कोई सवाल हो तो पूछ लीजिए? | - |
| ठीक है। | सर ये कंफर्म हां सर बताइए। | `goodbye` आपका समय देने के लिए धन्यवाद जी, आपका दिन शुभ हो! | - |

### c08012cb-c69 — Moderate, human outcome: Meeting Done - Moderate

Human call: 24 customer turns, 53 agent turns, 1 questions asked, 3 detours, 12.1 words per agent turn; facts the customer gave: location, roof.

| metric | human | bot 1.0.0 | bot 3.0.0 |
|---|---|---|---|
| bot turns to the end | 53 | 6 | 15 |
| questions asked | 1 | 3 | 11 |
| repeated asks | - | 1 | 1 |
| detours handled / given | 3 / 3 | 0 / 2 | 0 / 3 |
| FAQ misses | - | 0 | 0 |
| fact groups collected | 2 | 0 | 6 |
| diverged questions | - | 0 | 6 |
| words per bot turn (max) | 12.1 | 26.5 (47) | 16.7 (23) |
| outcome | Meeting Done - Moderate | Handover | Meeting Scheduled |

| customer (masked) | human agent next | bot 1.0.0 | bot 3.0.0 |
|---|---|---|---|
| हां जी। | जी सर मैं सोलर स्क्वायर एनर्जी से बात कर रहा हूं। जी जी रूफटॉप सोलर सर। हरि ओम [name] [name] [name] जी से रेफ… | `intro` जी, मैं Pari बोल रही हूँ SolarSquare से। आपने solar के लिए enquiry की… | `intro` जी, मैं Pari बात कर रही हूँ SolarSquare से। आपकी solar की enquiry आई … |
| [name] [name] [name] जी कौन है? | सर आपका रेफरेंस आया था [name] [name] [name] मतलब सोलर के लिए आप प्लान कर रहे हैं सर? | `qa_discom_paperwork` SolarSquare design, installation और DISCOM से जुड़े काम, जैसे net met…<br>`ask_open` तो बताइए। आप घर के लिए solar के बारे में क्या सोच रहे थे? | `qa_discom_paperwork` Net metering जैसे DISCOM के काम SolarSquare संभालती है, आपको चक्कर नह…<br>`ask_bill` तो बिल, महीने का कितना आता है? |
| कहां से बात कर रहे हैं सर मतलब सिटी कौन सी है आपकी? *[question:city_coverage]* | मैं तो पुणे से बात कर रहा हूं सर सोलर स्क्वायर एनर्जी। | `pitch_short` आपकी जानकारी के लिए बता दूँ, हम installation से पहले दो फ्री विज़िट क…<br>`ask_permission` और क्या मैं कुछ बातें पूछ लूँ, ताकि visit की सही तैयारी हो सके? | `reask_prefix` माफ़ कीजिए, ठीक से सुनाई नहीं दिया,<br>`ask_bill_over_1500` सही रकम न पता हो तो चलेगा। बिल डेढ़ हज़ार से ज़्यादा आता है? |
| 3000 *[diverged]* |  | `ask_permission` आपके घर के हिसाब से सही design बने, इसके लिए कुछ बातें पूछनी हैं। चार… | `ack_bill` अच्छा, तीन हज़ार के आस-पास.<br>`ask_meter` और subsidy के paperwork के लिए, घर का सरकारी meter किसके नाम पर है? |
| सर संडे को पॉसिबल हो पाएगा। *[intent:hurry]* | ओके। सर देखिए फर्स्ट विजिट में इफ फैमिली मेंबर कोई अवेलेबल है वो भी चलेगा सर। लाइक बस छत दिखा। | `handover` मैं आपकी बात अपनी team के एक सदस्य को दे रही हूँ, वो आपकी बेहतर मदद क… | `reask_prefix` जी, एक बार फिर पूछ लेती हूँ,<br>`ask_meter` मैं meter के बारे में पूछ रही थी, वो किसके नाम पर है? |
| mere naam par hai *[diverged]* |  | - | `ack_5` ओके<br>`ask_roof_combo` अब छत की बात, पक्की लेंटर वाली है या टीन की, और कितनी बड़ी? |
| सर जो कंसलटेंट आएंगे तो वो फोन भी तो करेंगे ना। *[question:visit_prep]* | जी बिल्कुल सर फोन करके आपके लोकेशन पे आएंगे। | - | `reask_prefix` माफ़ कीजिए, ठीक से सुनाई नहीं दिया,<br>`ask_roof_type` बस ये जानना था, छत सीमेंट की पक्की है या टीन की चादर वाली? |
| नहीं नहीं स्पेस तो काफी है स्पेस तो काफी है सर स्पेस काफी है। | जी जी जी जी। सर क्यों मतलब क्या है सर हम फीजिबिलिटी चेक क्यों करवाते हैं पहली बात तो। हम सर पहले ना डायरेक्ट … | - | `skip_kind` कोई बात नहीं जी, यह expert visit पर देख लेंगे.<br>`ask_roof_area` और छत लगभग कितने गज की होगी? |
| lanter ki hai, 400 sqft *[diverged]* |  | - | `ask_property` और घर independent है न, या apartment में? |
| independent house hai *[diverged]* |  | - | `ack_negative` समझ सकती हूँ जी।<br>`ask_location` और सही team भेजने के लिए, शहर और pincode क्या है? |
| अच्छा पुणे से बात कर रहे हैं। जी जी जी पुणे से बात कर रहे हैं। | जी सर बेसिकली क्या होता है हमारे कंपनी जो है सोलर स्क्वायर एनर्जी दो फ्री ऑफ कॉस्ट विजिट प्रोवाइड करते हैं। फ… | - | `ack_city` अच्छा, पुणे से हैं आप!<br>`ask_timeline_finance` और कब तक लगवाने का सोचा है, EMI की जानकारी भी चाहिए? |
| dekhte hain *[diverged]* |  | - | `close_offer` वो expert visit पर बता देंगे। पहली visit कल रख दूँ, सुबह, दोपहर या शा… |
| shaam *[diverged]* |  | - | `close_recap_3` ठीक है जी, कल शाम चार से छह note कर लिया।<br>`close_whatsapp` Team WhatsApp पर confirm करेगी, location वहीं भेज दीजिएगा। कुछ पूछना … |
| नहीं नहीं मैं ये कहना चाह रहा हूं कोटेशन मुझे एडवांस में नहीं मिल सकत… | नहीं बिल्कुल बिल्कुल नहीं तो सर कंसलटेंट विजिट करवा सकता हूं मैं। सेकंड विजिट डायरेक्ट। | - | `goodbye` आपका समय देने के लिए धन्यवाद जी, आपका दिन शुभ हो! |

### 6df2a30a-89c — Moderate, human outcome: Call Later

Human call: 12 customer turns, 15 agent turns, 1 questions asked, 4 detours, 9.7 words per agent turn; facts the customer gave: location, property.

| metric | human | bot 1.0.0 | bot 3.0.0 |
|---|---|---|---|
| bot turns to the end | 15 | 4 | 4 |
| questions asked | 1 | 0 | 1 |
| repeated asks | - | 0 | 0 |
| detours handled / given | 4 / 4 | 0 / 1 | 0 / 1 |
| FAQ misses | - | 0 | 0 |
| fact groups collected | 2 | 0 | 0 |
| diverged questions | - | 1 | 1 |
| words per bot turn (max) | 9.7 | 19.8 (30) | 16.0 (20) |
| outcome | Call Later | Handover | Handover |

| customer (masked) | human agent next | bot 1.0.0 | bot 3.0.0 |
|---|---|---|---|
| haan *[diverged]* |  | `intro` जी, मैं Pari बोल रही हूँ SolarSquare से। आपने solar के लिए enquiry की… | `intro` जी, मैं Pari बात कर रही हूँ SolarSquare से। आपकी solar की enquiry आई … |
| [name] [name] [name] [name] mai bolna chah raha hu yaar kal se [name]… | Sir humari meeting hi hoti hai direct. Baat [name] nahi kara paungi mai abhi. Consultant aapke area pe aa jay… | `intro` मैं Pari, SolarSquare से, आपकी solar enquiry पर। अगर अभी सही समय नहीं… | `pitch_visit` बढ़िया जी। पहली free visit में छत देखकर design बनता है।<br>`ask_bill` उसके लिए, महीने का बिल लगभग कितना आता है? |
| Madam abhi baat kara dijiye abhi kar lunga mai to. *[intent:hurry]* | Sir baat nahi bol rahi hu free free consultation visit hai usme consultant aapke ghar aayenge sir. | `handover` मैं आपकी बात अपनी team के एक सदस्य को दे रही हूँ, वो आपकी बेहतर मदद क… | `handover` मैं आपकी बात अपनी team के एक सदस्य को दे रही हूँ, वो आपकी बेहतर मदद क… |

## Worst tier

### DIA29804c19a — Cold, human outcome: Call Later

Human call: 28 customer turns, 48 agent turns, 6 questions asked, 9 detours, 10.6 words per agent turn; facts the customer gave: location, noc, property, roof.

| metric | human | bot 1.0.0 | bot 3.0.0 |
|---|---|---|---|
| bot turns to the end | 48 | 11 | 20 |
| questions asked | 6 | 8 | 16 |
| repeated asks | - | 6 | 5 |
| detours handled / given | 9 / 9 | 3 / 4 | 5 / 9 |
| FAQ misses | - | 0 | 0 |
| fact groups collected | 4 | 0 | 6 |
| diverged questions | - | 1 | 4 |
| words per bot turn (max) | 10.6 | 29.2 (47) | 17.4 (23) |
| outcome | Call Later | Handover | Meeting Scheduled |

| customer (masked) | human agent next | bot 1.0.0 | bot 3.0.0 |
|---|---|---|---|
| haan *[diverged]* |  | `intro` जी, मैं Pari बोल रही हूँ SolarSquare से। आपने solar के लिए enquiry की… | `intro` जी, मैं Pari बात कर रही हूँ SolarSquare से। आपकी solar की enquiry आई … |
| Ji. | Achha, theek hai sir. Aur sir dekhiye company ki taraf se aapke ghar par do visit muft mein milti hai, jismei… | `ask_open` और बताइए, आप solar के बारे में क्या सोच रहे हैं? | `pitch_visit` बढ़िया जी। पहली free visit में छत देखकर design बनता है।<br>`ask_bill` उसके लिए, महीने का बिल लगभग कितना आता है? |
| 5 kilowatt ka lagwayenge kya kharcha aayega? *[question:warranty_general]* | Sir, mujhe 3 kilowatt ka approximately price bataaye, jo ki hai | `pitch_short` आपकी जानकारी के लिए बता दूँ, हम installation से पहले दो फ्री विज़िट क…<br>`ask_permission` और क्या मैं कुछ बातें पूछ लूँ, ताकि visit की सही तैयारी हो सके? | `reask_prefix` माफ़ कीजिए, ठीक से सुनाई नहीं दिया,<br>`ask_bill_over_1500` सही रकम न पता हो तो चलेगा। बिल डेढ़ हज़ार से ज़्यादा आता है? |
| 3000 *[diverged]* |  | `qa_company_background` SolarSquare घरों, societies और businesses के लिए rooftop solar की com…<br>`ask_permission` आपके घर के हिसाब से सही design बने, इसके लिए कुछ बातें पूछनी हैं। चार… | `ack_bill` अच्छा, तीन हज़ार के आस-पास.<br>`ask_meter` और subsidy के paperwork के लिए, घर का सरकारी meter किसके नाम पर है? |
| Aur ye kitna load lega, AC chalayega? *[question:ac_on_solar]* | Haan sir, zaroor. Kyun nahi? | `qa_ac_on_solar` क्या-क्या चलेगा, यह system के size पर निर्भर करता है, और expert visit…<br>`ask_permission` अगर ठीक लगे तो दो-तीन बातें पूछ लूँ आपके घर के बारे में? | `qa_ac_on_solar` क्या चलेगा, यह system के size पर है, expert visit पर तय होगा.<br>`ask_meter` तो meter किसके नाम पर है? |
| mere naam par hai *[diverged]* |  | `faq_again_prefix` जैसा मैंने बताया,<br>`qa_company_background` SolarSquare घरों, societies और businesses के लिए rooftop solar की com…<br>`ask_permission` मैं आपके घर के बारे में कुछ बातें पूछ सकती हूँ? | `ack_5` ओके<br>`ask_roof_combo` अब छत की बात, पक्की लेंटर वाली है या टीन की, और कितनी बड़ी? |
| Kitna AC chalayega? *[question:panel_life]* | Sir, yeh toh details hamare solar expert bata sakte hain kyunki woh unki expertise hai, right? Toh sir, aapka… | `faq_again_prefix` जी, जैसा बताया था,<br>`qa_ac_on_solar` क्या-क्या चलेगा, यह system के size पर निर्भर करता है, और expert visit…<br>`ask_permission` आपके घर के हिसाब से सही design बने, इसके लिए कुछ बातें पूछनी हैं। चार… | `qa_ac_on_solar` क्या चलेगा, यह system के size पर है, expert visit पर तय होगा.<br>`ask_roof_combo` तो छत पक्की है या टीन की? |
| Ab jo aapko required ho madam, main lagwa diya jaayega aur kya. | 350 square feet se zyada jagah honi chahiye sir. | `ask_permission` अगर ठीक लगे तो दो-तीन बातें पूछ लूँ आपके घर के बारे में? | `reask_prefix` जी, एक बार फिर पूछ लेती हूँ,<br>`ask_roof_type` बस ये जानना था, छत सीमेंट की पक्की है या टीन की चादर वाली? |
| Kiraaye mein thodi na lagwa diya jaayega. *[objection:roof_safety]* | Woh bhi sahi hai sir, lekin mujhe laga aap apartment mein bhi reh sakte ho na. | `rebuttal_not_interested` कोई बात नहीं जी. बस इतना कि visit free है और कोई commitment नहीं, तो …<br>`ask_permission` मैं आपके घर के बारे में कुछ बातें पूछ सकती हूँ? | `skip_kind` कोई बात नहीं जी, यह expert visit पर देख लेंगे.<br>`ask_roof_area` और छत लगभग कितने गज की होगी? |
| 350 square feet se zyada jagah honi chahiye, mil jaayega. | Haan, haan, theek hai sir. Aur aapka bill kitna aata hai sir monthly? | `handover` मैं आपकी बात अपनी team के एक सदस्य को दे रही हूँ, वो आपकी बेहतर मदद क… | `ask_property` और घर independent है न, या apartment में? |
| Aa jaayenge. Kya Balrampur mein bhi service deti hai aap log? *[question:city_coverage]* | Sir, wahan ka pincode check karna padega. 271 | - | `reask_prefix` माफ़ कीजिए, ठीक से सुनाई नहीं दिया,<br>`ask_property` आप अपने independent घर में रहते हैं, या apartment या society में? |
| Nahi, apartment hai, apartment hai matlab haan apartment hai. | Matlab Society mein aapka single apartment hai, right? Theek hai sir, aur construction ko complete kar denge.… | - | `ack_2` जी, ठीक है<br>`ask_noc` Apartment में छत के लिए permission लगती है। Society से NOC मिल जाएगा? |
| 208. Yeh panel wanal sab aap hi company karata hai ki doosre company … *[question:local_vendor_compare]* | Sir, doosri company ka rehta hai, jismein Nahi sir. Navitas Solar, Rayzon, aur Premier Energies ke saath hama… | - | `rebuttal_competitor` जी, ज़रूर compare कीजिए। बस हमारा free design भी देख लीजिए।<br>`ask_noc` तो society से NOC मिल पाएगा? |
| NOC kisi se leni nahi, woh upar society LDA ki taraf se NOC mil jaaye… | Haan, society se NOC chahiye aapke solar installation ke liye, toh mil sakta hai kya woh? | - | `reask_prefix` जी, एक बार फिर पूछ लेती हूँ,<br>`ask_noc` छत आपकी अपनी है, या society से permission मिल सकती है? |
| Yeh pata nahi kahan banati hai aap log, iska koi pata hi nahi kaun si… *[objection:trust]* | Sir, woh bhi | - | `qa_ac_on_solar` क्या चलेगा, यह system के size पर है, expert visit पर तय होगा.<br>`ask_location` तो, आपका शहर और pincode क्या है? |
| Nahi, Lucknow mein nahi hai. Abhi Balrampur chale gaye hain. | Theek hai sir, aap kab tak wapas aa jaoge? | - | `ack_city` अच्छा, Lucknow से हैं आप!<br>`ask_timeline_finance` और कब तक लगवाने का सोचा है, EMI की जानकारी भी चाहिए? |
| Bhai Tata ka aa raha hai, Microtek ka aa raha hai, Luminous ka aa rah… *[objection:trust]* | Sir, yeh hamara product hai na, jismein hum khud manufacture karwate hain. | - | `qa_ac_on_solar` क्या चलेगा, यह system के size पर है, expert visit पर तय होगा.<br>`close_offer` तो visit कल सुबह, दोपहर या शाम? |
| shaam *[diverged]* |  | - | `close_recap_3` ठीक है जी, कल शाम चार से छह note कर लिया।<br>`close_whatsapp` Team WhatsApp पर confirm करेगी, location वहीं भेज दीजिएगा। कुछ पूछना … |
| Woh usi mein hai 2.20 mein? 2.30 mein? *[question:battery_needed]* | Haan sir, ussi mein sara hota hai. | - | `goodbye` आपका समय देने के लिए धन्यवाद जी, आपका दिन शुभ हो! |

### 1ee6b55d-641 — Cold, human outcome: Lost In Qualification

Human call: 25 customer turns, 40 agent turns, 2 questions asked, 5 detours, 15.7 words per agent turn; facts the customer gave: location, property, slot, timeline.

| metric | human | bot 1.0.0 | bot 3.0.0 |
|---|---|---|---|
| bot turns to the end | 40 | 11 | 11 |
| questions asked | 2 | 7 | 7 |
| repeated asks | - | 1 | 1 |
| detours handled / given | 5 / 5 | 1 / 4 | 1 / 4 |
| FAQ misses | - | 0 | 0 |
| fact groups collected | 4 | 2 | 3 |
| diverged questions | - | 4 | 5 |
| words per bot turn (max) | 15.7 | 20.6 (47) | 15.3 (21) |
| outcome | Lost In Qualification | Call Back - Interested | Call Back - Interested |

| customer (masked) | human agent next | bot 1.0.0 | bot 3.0.0 |
|---|---|---|---|
| haan *[diverged]* |  | `intro` जी, मैं Pari बोल रही हूँ SolarSquare से। आपने solar के लिए enquiry की… | `intro` जी, मैं Pari बात कर रही हूँ SolarSquare से। आपकी solar की enquiry आई … |
| Yes | [name] जी आपने हमारी वेबसाइट पर इंक्वायरी किया था सोलर सिस्टम लगाने के लिए। | `ask_open` और बताइए, आप solar के बारे में क्या सोच रहे हैं? | `pitch_visit` बढ़िया जी। पहली free visit में छत देखकर design बनता है।<br>`ask_bill` उसके लिए, महीने का बिल लगभग कितना आता है? |
| Okay. Actually requirement 5 kilowatt की तो आपके यहां एस्टीमेट कॉस्ट … *[question:price_total]* | एक्चुअली जो प्राइस जो होता है वो ओवरऑल कॉस्ट पर डिपेंड करता है। पैनल का, वायरिंग, कंपोनेंट्स, इंस्टॉलेशन चार्… | `pitch_short` आपकी जानकारी के लिए बता दूँ, हम installation से पहले दो फ्री विज़िट क…<br>`ask_permission` और क्या मैं कुछ बातें पूछ लूँ, ताकि visit की सही तैयारी हो सके? | `reask_prefix` माफ़ कीजिए, ठीक से सुनाई नहीं दिया,<br>`ask_bill_over_1500` सही रकम न पता हो तो चलेगा। बिल डेढ़ हज़ार से ज़्यादा आता है? |
| 3000 *[diverged]* |  | `ack_1` हाँ जी<br>`ask_bill` और आपका average monthly बिजली का बिल roughly कितना आ जाता है? | `ack_bill` अच्छा, तीन हज़ार के आस-पास.<br>`ask_meter` और subsidy के paperwork के लिए, घर का सरकारी meter किसके नाम पर है? |
| नहीं जब भी आप इन्हें ये सोलर पैनल लगाएं जब भी उसके एक एस्टीमेट कॉस्ट … *[objection:price]* | क्या बोले सर आपने? सॉरी रिपीट कीजिए। | `reask_prefix` माफ़ कीजिए, ठीक से सुनाई नहीं दिया,<br>`ask_bill_over_1500` सही रकम न पता हो तो भी चलेगा। बस इतना बताइए, क्या बिल डेढ़ हज़ार से ज… | `reask_prefix` जी, एक बार फिर पूछ लेती हूँ,<br>`ask_meter` मैं meter के बारे में पूछ रही थी, वो किसके नाम पर है? |
| mere naam par hai *[diverged]* |  | `ack_bill` अच्छा, तीन हज़ार के आस-पास.<br>`ask_meter` और आपके घर में सरकारी बिजली का meter लगा हुआ है, जो किसके नाम पर है? | `ack_8` जी<br>`ask_roof_combo` अब छत की बात, पक्की लेंटर वाली है या टीन की, और कितनी बड़ी? |
| क्या *[question:install_time]* | कल के हमारे पास देखिए तीन स्लॉट्स हैं। 9:30 to 11:30, 12:30 to 2:30 and 4 PM to 6 PM। आप बताइए आप कब कराना चा… | `ask_meter` ताकि आगे का process सही बता सकें, मैं meter के बारे में पूछ रही हूँ। … | `ask_roof_type` छत पक्की है या टीन की? |
| lanter ki hai, 400 sqft *[diverged]* |  | `ask_roof_combo` और छत कैसी है, पक्की लेंटर वाली या टीन की, और लगभग कितने गज की? | `say_back_roof_size` अच्छा, 400 square feet.<br>`ask_property` और घर independent है न, या apartment में? |
| नहीं 12:30 I am busy. *[objection:think_later]* | सर स्लॉट टाइमिंग है 12:30 to 2:30 तो उसके बीच में वो आपको कॉल करते हैं। आप बता सकते हैं कौन से टाइम? | `callback_confirm` ठीक है, मैं आज दोपहर साढ़े बारह बजे call करती हूँ, ठीक रहेगा? | `callback_confirm` ठीक है, मैं आज दोपहर साढ़े बारह बजे call करती हूँ, ठीक रहेगा? |
| haan *[diverged]* |  | `callback_close` ठीक है जी, मैंने note कर लिया है और हमारी team आपसे संपर्क करेगी. धन्… | `callback_close` ठीक है जी, मैंने note कर लिया है और हमारी team आपसे संपर्क करेगी. धन्… |

### DIAd1f744b11 — Cold, human outcome: Call Later

Human call: 11 customer turns, 20 agent turns, 0 questions asked, 2 detours, 14.1 words per agent turn; facts the customer gave: timeline.

| metric | human | bot 1.0.0 | bot 3.0.0 |
|---|---|---|---|
| bot turns to the end | 20 | 7 | 7 |
| questions asked | 0 | 2 | 3 |
| repeated asks | - | 0 | 0 |
| detours handled / given | 2 / 2 | 2 / 2 | 2 / 2 |
| FAQ misses | - | 0 | 0 |
| fact groups collected | 1 | 1 | 2 |
| diverged questions | - | 1 | 2 |
| words per bot turn (max) | 14.1 | 22.4 (68) | 15.3 (20) |
| outcome | Call Later | Call Back - Interested | Call Back - Interested |

| customer (masked) | human agent next | bot 1.0.0 | bot 3.0.0 |
|---|---|---|---|
| Haan ji | Ji [name] ji namaskar. Sir [name] baat kar raha hoon Solar Square se. | `intro` जी, मैं Pari बोल रही हूँ SolarSquare से। आपने solar के लिए enquiry की… | `intro` जी, मैं Pari बात कर रही हूँ SolarSquare से। आपकी solar की enquiry आई … |
| Haan sir namaskar. Haan ji. | Aapki sir inquiry aayi thi hamare paas solar ke regarding. Toh plan kar rahe hain kya? | `ask_open` और बताइए, आप solar के बारे में क्या सोच रहे हैं? | `pitch_visit` बढ़िया जी। पहली free visit में छत देखकर design बनता है।<br>`ask_bill` उसके लिए, महीने का बिल लगभग कितना आता है? |
| Achha agar meri 100 unit free aa rahi hai present mein. Hmm hmm. Tab … *[question:subsidy_amount]* | Tab milegi aapko 17,000 plus. Nahi toh 78 toh milegi hi milegi aapko. | `qa_zero_bill` इसका सही जवाब आपके घर देखकर ही मिलेगा, हमारे expert visit पर आपको साफ…<br>`pitch_short` आपकी जानकारी के लिए बता दूँ, हम installation से पहले दो फ्री विज़िट क…<br>`ask_permission` आपके घर के हिसाब से सही design बने, इसके लिए कुछ बातें पूछनी हैं। चार… | `qa_subsidy_amount` इसका सही जवाब घर देखकर ही मिलेगा, expert visit पर साफ़ बताएँगे.<br>`ask_meter` तो meter किसके नाम पर है? |
| mere naam par hai *[diverged]* |  | `hold_ok` जी ज़रूर, आराम से देख लीजिए, मैं line पर हूँ. | `ack_8` जी<br>`ask_roof_combo` अब छत की बात, पक्की लेंटर वाली है या टीन की, और कितनी बड़ी? |
| Sir main evening mein baat kar loon kya aapse? Evening mein call back… *[intent:callback]* | Achha achha evening mein kitne baje? | `callback_confirm` ठीक है, मैं आज शाम पाँच बजे call करती हूँ, ठीक रहेगा? | `callback_confirm` ठीक है, मैं आज शाम पाँच बजे call करती हूँ, ठीक रहेगा? |
| haan *[diverged]* |  | `callback_close` ठीक है जी, मैंने note कर लिया है और हमारी team आपसे संपर्क करेगी. धन्… | `callback_close` ठीक है जी, मैंने note कर लिया है और हमारी team आपसे संपर्क करेगी. धन्… |

