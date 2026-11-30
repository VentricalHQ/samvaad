# TECH-90: gender slots in the live Pari scripts

One script per family for every persona (persona: any). A first-person gendered word is written {g:FEMININE|MASCULINE}, one slot per word. Track A's renderer (bb235a4) picks the persona's side. Words about other people (the team, the expert, the customer, the enquiry) are unchanged. The masculine halves come from the live Pari text, not from the old Rohit copies.

## Checks

| script | slotted lines | slots | Track A validator (bb235a4 content_problems) | rendered female == live Pari text | feminine forms left in the male render |
|---|---|---|---|---|---|
| SOP 12.2.0 -> 12.2.1 (content/v9) | 43 | 48 | 0 problems | yes (whole parsed yaml) | none |
| Our 10.6.0 -> 10.6.1 (content/v10_own) | 43 | 48 | 0 problems | yes | none |

Masculine forms: रही->रहा, थी->था after रही, -ती हूँ->-ता हूँ, -ूँगी/-ऊँगी->-गा, मैं ... समझी->समझा, समझ गई->गया, मैं ... की AI assistant->का. समझी and पाऊँगी (missed by to_gender) were checked by hand. Unslotted lines with मैं were reviewed: मैंने ... समझा, मैंने note कर लिया, call करूँ, पूछ लूँ, मैं line पर हूँ read the same for both genders.

Tests on bb235a4 with these files: same results as with the live unslotted files (11 SOP-flow failures there already: that branch's code predates 12.2.0), plus test_gender_slots::test_one_slotted_script_renders_the_exact_text_of_both_copies, which builds its own slots from content/v10_own and so expects that file unslotted.

## Every slot: SOP (content/v9)

```
lead_qualification.yaml:108
  - - "नमस्ते! मैं {agent} बात कर रही हूँ SolarSquare से। क्या मेरी बात {name} जी से हो रही है?"
  + - "नमस्ते! मैं {agent} बात कर {g:रही|रहा} हूँ SolarSquare से। क्या मेरी बात {name} जी से हो रही है?"
lead_qualification.yaml:111
  - - "Good morning! मैं {agent} बात कर रही हूँ SolarSquare से। क्या {name} जी से बात हो रही है?"
  + - "Good morning! मैं {agent} बात कर {g:रही|रहा} हूँ SolarSquare से। क्या {name} जी से बात हो रही है?"
lead_qualification.yaml:114
  - - "Good afternoon! मैं {agent} बात कर रही हूँ SolarSquare से। क्या {name} जी से बात हो रही है?"
  + - "Good afternoon! मैं {agent} बात कर {g:रही|रहा} हूँ SolarSquare से। क्या {name} जी से बात हो रही है?"
lead_qualification.yaml:117
  - - "Good evening! मैं {agent} बात कर रही हूँ SolarSquare से। क्या {name} जी से बात हो रही है?"
  + - "Good evening! मैं {agent} बात कर {g:रही|रहा} हूँ SolarSquare से। क्या {name} जी से बात हो रही है?"
lead_qualification.yaml:125
  - - "माफ़ कीजिए, क्या मैं {name} जी से ही बात कर रही हूँ?"
  + - "माफ़ कीजिए, क्या मैं {name} जी से ही बात कर {g:रही|रहा} हूँ?"
lead_qualification.yaml:191
  - - "बिल समझ गई। पहले एक free visit होती है, consultant छत देखकर सही system बताएँगे।"
  + - "बिल समझ {g:गई|गया}। पहले एक free visit होती है, consultant छत देखकर सही system बताएँगे।"
lead_qualification.yaml:253
  - - "मैं आपके घर के बारे में कुछ बातें पूछ सकती हूँ?"
  + - "मैं आपके घर के बारे में कुछ बातें पूछ {g:सकती|सकता} हूँ?"
lead_qualification.yaml:306
  - - "माफ़ कीजिए, उस बारे में मैं नहीं बता पाऊँगी, मैं आपकी solar enquiry के लिए call कर रही हूँ।"
  + - "माफ़ कीजिए, उस बारे में मैं नहीं बता {g:पाऊँगी|पाऊँगा}, मैं आपकी solar enquiry के लिए call कर {g:रही|रहा} हूँ।"
lead_qualification.yaml:393
  - - "मैं पूछ रही थी, घर पर सरकारी बिजली का पक्का meter लगा है?"
  + - "मैं पूछ {g:रही|रहा} {g:थी|था}, घर पर सरकारी बिजली का पक्का meter लगा है?"
lead_qualification.yaml:542
  - - "तो permission मिलना मुश्किल है, मैं सही समझी?"
  + - "तो permission मिलना मुश्किल है, मैं सही {g:समझी|समझा}?"
lead_qualification.yaml:599
  - - "मैं पूछ रही थी, बिजली का meter किसके नाम पर है?"
  + - "मैं पूछ {g:रही|रहा} {g:थी|था}, बिजली का meter किसके नाम पर है?"
lead_qualification.yaml:777
  - - "ठीक है, मैं {when} call करती हूँ, ठीक रहेगा?"
  + - "ठीक है, मैं {when} call {g:करती|करता} हूँ, ठीक रहेगा?"
lead_qualification.yaml:779
  - - "तो मैं {when} call करूँगी, ठीक है ना?"
  + - "तो मैं {when} call {g:करूँगी|करूँगा}, ठीक है ना?"
lead_qualification.yaml:812
  - - "तो बिल डेढ़ हज़ार से कम ही आता है। मैं सही समझ रही हूँ?"
  + - "तो बिल डेढ़ हज़ार से कम ही आता है। मैं सही समझ {g:रही|रहा} हूँ?"
lead_qualification.yaml:848
  - - "तो छत करीब अट्ठाईस गज से भी छोटी है, मैं सही समझी?"
  + - "तो छत करीब अट्ठाईस गज से भी छोटी है, मैं सही {g:समझी|समझा}?"
lead_qualification.yaml:855
  - - "तो society से छत की permission नहीं मिलेगी, मैं सही समझी?"
  + - "तो society से छत की permission नहीं मिलेगी, मैं सही {g:समझी|समझा}?"
lead_qualification.yaml:872
  - - "माफ़ कीजिए जी, आपका समय ले रही हूँ। बस थोड़ा सा और।"
  + - "माफ़ कीजिए जी, आपका समय ले {g:रही|रहा} हूँ। बस थोड़ा सा और।"
lead_qualification.yaml:911
  - - "समझ सकती हूँ, मैं आपकी दिक्कत note कर लेती हूँ."
  + - "समझ {g:सकती|सकता} हूँ, मैं आपकी दिक्कत note कर {g:लेती|लेता} हूँ."
lead_qualification.yaml:912
  - - "यह बताने के लिए धन्यवाद, मैं इसे note कर लेती हूँ."
  + - "यह बताने के लिए धन्यवाद, मैं इसे note कर {g:लेती|लेता} हूँ."
lead_qualification.yaml:918
  - - "इसके लिए मैं आपकी बात अपनी support team तक पहुँचा देती हूँ, वो आपसे संपर्क करेंगे."
  + - "इसके लिए मैं आपकी बात अपनी support team तक पहुँचा {g:देती|देता} हूँ, वो आपसे संपर्क करेंगे."
lead_qualification.yaml:919
  - - "यह हमारी support team देखती है, मैं उन्हें आपकी दिक्कत बता देती हूँ, वो आपसे बात करेंगे."
  + - "यह हमारी support team देखती है, मैं उन्हें आपकी दिक्कत बता {g:देती|देता} हूँ, वो आपसे बात करेंगे."
lead_qualification.yaml:934
  - - "तो कल {slot} रख देती हूँ, ठीक है?"
  + - "तो कल {slot} रख {g:देती|देता} हूँ, ठीक है?"
lead_qualification.yaml:935
  - - "चलिए, कल {slot} का slot रख देती हूँ, ठीक रहेगा?"
  + - "चलिए, कल {slot} का slot रख {g:देती|देता} हूँ, ठीक रहेगा?"
lead_qualification.yaml:936
  - - "तो कल {slot} रख देती हूँ, ठीक है ना?"
  + - "तो कल {slot} रख {g:देती|देता} हूँ, ठीक है ना?"
lead_qualification.yaml:943
  - - "ध्यान रखूँगी, धन्यवाद।"
  + - "ध्यान {g:रखूँगी|रखूँगा}, धन्यवाद।"
lead_qualification.yaml:944
  - - "आगे से ध्यान रखूँगी, धन्यवाद।"
  + - "आगे से ध्यान {g:रखूँगी|रखूँगा}, धन्यवाद।"
lead_qualification.yaml:1091
  - - "एक बार फिर पूछ लेती हूँ,"
  + - "एक बार फिर पूछ {g:लेती|लेता} हूँ,"
lead_qualification.yaml:1106
  - - "कोई बात नहीं, मैं short में बता देती हूँ."
  + - "कोई बात नहीं, मैं short में बता {g:देती|देता} हूँ."
lead_qualification.yaml:1147
  - - "ठीक है, दोबारा कब call कर सकती हूँ?"
  + - "ठीक है, दोबारा कब call कर {g:सकती|सकता} हूँ?"
lead_qualification.yaml:1199
  - - "मैं आपकी बात अपनी team के एक सदस्य को दे रही हूँ, वो आपकी बेहतर मदद करेंगे."
  + - "मैं आपकी बात अपनी team के एक सदस्य को दे {g:रही|रहा} हूँ, वो आपकी बेहतर मदद करेंगे."
lead_qualification.yaml:1305
  - - "मैं SolarSquare की तरफ़ से आपकी solar enquiry के लिए बात कर रही हूँ।"
  + - "मैं SolarSquare की तरफ़ से आपकी solar enquiry के लिए बात कर {g:रही|रहा} हूँ।"
lead_qualification.yaml:1313
  - - "बस एक-दो बातें और, फिर visit का time ले लेती हूँ।"
  + - "बस एक-दो बातें और, फिर visit का time ले {g:लेती|लेता} हूँ।"
lead_qualification.yaml:1376
  - - "मैं समझ रही हूँ, आपको number चाहिए। Consultant से quotation के साथ call करवा दूँ?"
  + - "मैं समझ {g:रही|रहा} हूँ, आपको number चाहिए। Consultant से quotation के साथ call करवा दूँ?"
lead_qualification.yaml:1377
  - - "समझ सकती हूँ, आपको number चाहिए। Consultant quotation के साथ call करें, ठीक रहेगा?"
  + - "समझ {g:सकती|सकता} हूँ, आपको number चाहिए। Consultant quotation के साथ call करें, ठीक रहेगा?"
lead_qualification.yaml:1384
  - - "मैं समझ रही हूँ, आपको price चाहिए। Expert आपको call करके बताएँगे, कब ठीक रहेगा?"
  + - "मैं समझ {g:रही|रहा} हूँ, आपको price चाहिए। Expert आपको call करके बताएँगे, कब ठीक रहेगा?"
lead_qualification.yaml:1392
  - - "मैं expert से आपको call करवा देती हूँ, कब ठीक रहेगा?"
  + - "मैं expert से आपको call करवा {g:देती|देता} हूँ, कब ठीक रहेगा?"
lead_qualification.yaml:1436
  - - "समझ सकती हूँ। Financing के options से शुरू में कम पैसे लगते हैं, terms expert बताएँगे।"
  + - "समझ {g:सकती|सकता} हूँ। Financing के options से शुरू में कम पैसे लगते हैं, terms expert बताएँगे।"
lead_qualification.yaml:1508
  - - "समझ सकती हूँ। चाहें तो एक बार free visit से देख लीजिए।"
  + - "समझ {g:सकती|सकता} हूँ। चाहें तो एक बार free visit से देख लीजिए।"
lead_qualification.yaml:1594
  - - "समझ सकती हूँ।"
  + - "समझ {g:सकती|सकता} हूँ।"
lead_qualification.yaml:1595
  - - "मैं समझ रही हूँ।"
  + - "मैं समझ {g:रही|रहा} हूँ।"
lead_qualification.yaml:1602
  - - {id: ack_4, tone: warm, text: {normal: ["समझ गई"]}}
  + - {id: ack_4, tone: warm, text: {normal: ["समझ {g:गई|गया}"]}}
lead_qualification.yaml:1629
  - - "मैं SolarSquare की AI assistant हूँ, आपकी बात हमारी team तक पहुँचाती हूँ।"
  + - "मैं SolarSquare {g:की|का} AI assistant हूँ, आपकी बात हमारी team तक {g:पहुँचाती|पहुँचाता} हूँ।"
lead_qualification.yaml:1630
  - - "जी हाँ, मैं SolarSquare की AI assistant हूँ। आपकी बात expert तक पहुँचाना मेरा काम है।"
  + - "जी हाँ, मैं SolarSquare {g:की|का} AI assistant हूँ। आपकी बात expert तक पहुँचाना मेरा काम है।"
```

## Every slot: Our (content/v10_own)

```
lead_qualification.yaml:109
  - - "नमस्ते! मैं {agent} बात कर रही हूँ SolarSquare से। क्या मेरी बात {name} जी से हो रही है?"
  + - "नमस्ते! मैं {agent} बात कर {g:रही|रहा} हूँ SolarSquare से। क्या मेरी बात {name} जी से हो रही है?"
lead_qualification.yaml:112
  - - "Good morning! मैं {agent} बात कर रही हूँ SolarSquare से। क्या {name} जी से बात हो रही है?"
  + - "Good morning! मैं {agent} बात कर {g:रही|रहा} हूँ SolarSquare से। क्या {name} जी से बात हो रही है?"
lead_qualification.yaml:115
  - - "Good afternoon! मैं {agent} बात कर रही हूँ SolarSquare से। क्या {name} जी से बात हो रही है?"
  + - "Good afternoon! मैं {agent} बात कर {g:रही|रहा} हूँ SolarSquare से। क्या {name} जी से बात हो रही है?"
lead_qualification.yaml:118
  - - "Good evening! मैं {agent} बात कर रही हूँ SolarSquare से। क्या {name} जी से बात हो रही है?"
  + - "Good evening! मैं {agent} बात कर {g:रही|रहा} हूँ SolarSquare से। क्या {name} जी से बात हो रही है?"
lead_qualification.yaml:126
  - - "माफ़ कीजिए, क्या मैं {name} जी से ही बात कर रही हूँ?"
  + - "माफ़ कीजिए, क्या मैं {name} जी से ही बात कर {g:रही|रहा} हूँ?"
lead_qualification.yaml:192
  - - "बिल समझ गई। पहले एक free visit होती है, consultant छत देखकर सही system बताएँगे।"
  + - "बिल समझ {g:गई|गया}। पहले एक free visit होती है, consultant छत देखकर सही system बताएँगे।"
lead_qualification.yaml:254
  - - "मैं आपके घर के बारे में कुछ बातें पूछ सकती हूँ?"
  + - "मैं आपके घर के बारे में कुछ बातें पूछ {g:सकती|सकता} हूँ?"
lead_qualification.yaml:307
  - - "माफ़ कीजिए, उस बारे में मैं नहीं बता पाऊँगी, मैं आपकी solar enquiry के लिए call कर रही हूँ।"
  + - "माफ़ कीजिए, उस बारे में मैं नहीं बता {g:पाऊँगी|पाऊँगा}, मैं आपकी solar enquiry के लिए call कर {g:रही|रहा} हूँ।"
lead_qualification.yaml:394
  - - "मैं पूछ रही थी, घर पर सरकारी बिजली का पक्का meter लगा है?"
  + - "मैं पूछ {g:रही|रहा} {g:थी|था}, घर पर सरकारी बिजली का पक्का meter लगा है?"
lead_qualification.yaml:547
  - - "तो permission मिलना मुश्किल है, मैं सही समझी?"
  + - "तो permission मिलना मुश्किल है, मैं सही {g:समझी|समझा}?"
lead_qualification.yaml:604
  - - "मैं पूछ रही थी, बिजली का meter किसके नाम पर है?"
  + - "मैं पूछ {g:रही|रहा} {g:थी|था}, बिजली का meter किसके नाम पर है?"
lead_qualification.yaml:782
  - - "ठीक है, मैं {when} call करती हूँ, ठीक रहेगा?"
  + - "ठीक है, मैं {when} call {g:करती|करता} हूँ, ठीक रहेगा?"
lead_qualification.yaml:784
  - - "तो मैं {when} call करूँगी, ठीक है ना?"
  + - "तो मैं {when} call {g:करूँगी|करूँगा}, ठीक है ना?"
lead_qualification.yaml:817
  - - "तो बिल डेढ़ हज़ार से कम ही आता है। मैं सही समझ रही हूँ?"
  + - "तो बिल डेढ़ हज़ार से कम ही आता है। मैं सही समझ {g:रही|रहा} हूँ?"
lead_qualification.yaml:853
  - - "तो छत करीब अट्ठाईस गज से भी छोटी है, मैं सही समझी?"
  + - "तो छत करीब अट्ठाईस गज से भी छोटी है, मैं सही {g:समझी|समझा}?"
lead_qualification.yaml:860
  - - "तो society से छत की permission नहीं मिलेगी, मैं सही समझी?"
  + - "तो society से छत की permission नहीं मिलेगी, मैं सही {g:समझी|समझा}?"
lead_qualification.yaml:877
  - - "माफ़ कीजिए जी, आपका समय ले रही हूँ। बस थोड़ा सा और।"
  + - "माफ़ कीजिए जी, आपका समय ले {g:रही|रहा} हूँ। बस थोड़ा सा और।"
lead_qualification.yaml:916
  - - "समझ सकती हूँ, मैं आपकी दिक्कत note कर लेती हूँ."
  + - "समझ {g:सकती|सकता} हूँ, मैं आपकी दिक्कत note कर {g:लेती|लेता} हूँ."
lead_qualification.yaml:917
  - - "यह बताने के लिए धन्यवाद, मैं इसे note कर लेती हूँ."
  + - "यह बताने के लिए धन्यवाद, मैं इसे note कर {g:लेती|लेता} हूँ."
lead_qualification.yaml:923
  - - "इसके लिए मैं आपकी बात अपनी support team तक पहुँचा देती हूँ, वो आपसे संपर्क करेंगे."
  + - "इसके लिए मैं आपकी बात अपनी support team तक पहुँचा {g:देती|देता} हूँ, वो आपसे संपर्क करेंगे."
lead_qualification.yaml:924
  - - "यह हमारी support team देखती है, मैं उन्हें आपकी दिक्कत बता देती हूँ, वो आपसे बात करेंगे."
  + - "यह हमारी support team देखती है, मैं उन्हें आपकी दिक्कत बता {g:देती|देता} हूँ, वो आपसे बात करेंगे."
lead_qualification.yaml:939
  - - "तो कल {slot} रख देती हूँ, ठीक है?"
  + - "तो कल {slot} रख {g:देती|देता} हूँ, ठीक है?"
lead_qualification.yaml:940
  - - "चलिए, कल {slot} का slot रख देती हूँ, ठीक रहेगा?"
  + - "चलिए, कल {slot} का slot रख {g:देती|देता} हूँ, ठीक रहेगा?"
lead_qualification.yaml:941
  - - "तो कल {slot} रख देती हूँ, ठीक है ना?"
  + - "तो कल {slot} रख {g:देती|देता} हूँ, ठीक है ना?"
lead_qualification.yaml:948
  - - "ध्यान रखूँगी, धन्यवाद।"
  + - "ध्यान {g:रखूँगी|रखूँगा}, धन्यवाद।"
lead_qualification.yaml:949
  - - "आगे से ध्यान रखूँगी, धन्यवाद।"
  + - "आगे से ध्यान {g:रखूँगी|रखूँगा}, धन्यवाद।"
lead_qualification.yaml:1104
  - - "एक बार फिर पूछ लेती हूँ,"
  + - "एक बार फिर पूछ {g:लेती|लेता} हूँ,"
lead_qualification.yaml:1119
  - - "कोई बात नहीं, मैं short में बता देती हूँ."
  + - "कोई बात नहीं, मैं short में बता {g:देती|देता} हूँ."
lead_qualification.yaml:1160
  - - "ठीक है, दोबारा कब call कर सकती हूँ?"
  + - "ठीक है, दोबारा कब call कर {g:सकती|सकता} हूँ?"
lead_qualification.yaml:1204
  - - "मैं आपकी बात अपनी team के एक सदस्य को दे रही हूँ, वो आपकी बेहतर मदद करेंगे."
  + - "मैं आपकी बात अपनी team के एक सदस्य को दे {g:रही|रहा} हूँ, वो आपकी बेहतर मदद करेंगे."
lead_qualification.yaml:1310
  - - "मैं SolarSquare की तरफ़ से आपकी solar enquiry के लिए बात कर रही हूँ।"
  + - "मैं SolarSquare की तरफ़ से आपकी solar enquiry के लिए बात कर {g:रही|रहा} हूँ।"
lead_qualification.yaml:1318
  - - "बस एक-दो बातें और, फिर visit का time ले लेती हूँ।"
  + - "बस एक-दो बातें और, फिर visit का time ले {g:लेती|लेता} हूँ।"
lead_qualification.yaml:1381
  - - "मैं समझ रही हूँ, आपको number चाहिए। Consultant से quotation के साथ call करवा दूँ?"
  + - "मैं समझ {g:रही|रहा} हूँ, आपको number चाहिए। Consultant से quotation के साथ call करवा दूँ?"
lead_qualification.yaml:1382
  - - "समझ सकती हूँ, आपको number चाहिए। Consultant quotation के साथ call करें, ठीक रहेगा?"
  + - "समझ {g:सकती|सकता} हूँ, आपको number चाहिए। Consultant quotation के साथ call करें, ठीक रहेगा?"
lead_qualification.yaml:1389
  - - "मैं समझ रही हूँ, आपको price चाहिए। Expert आपको call करके बताएँगे, कब ठीक रहेगा?"
  + - "मैं समझ {g:रही|रहा} हूँ, आपको price चाहिए। Expert आपको call करके बताएँगे, कब ठीक रहेगा?"
lead_qualification.yaml:1397
  - - "मैं expert से आपको call करवा देती हूँ, कब ठीक रहेगा?"
  + - "मैं expert से आपको call करवा {g:देती|देता} हूँ, कब ठीक रहेगा?"
lead_qualification.yaml:1441
  - - "समझ सकती हूँ। Financing के options से शुरू में कम पैसे लगते हैं, terms expert बताएँगे।"
  + - "समझ {g:सकती|सकता} हूँ। Financing के options से शुरू में कम पैसे लगते हैं, terms expert बताएँगे।"
lead_qualification.yaml:1513
  - - "समझ सकती हूँ। चाहें तो एक बार free visit से देख लीजिए।"
  + - "समझ {g:सकती|सकता} हूँ। चाहें तो एक बार free visit से देख लीजिए।"
lead_qualification.yaml:1599
  - - "समझ सकती हूँ।"
  + - "समझ {g:सकती|सकता} हूँ।"
lead_qualification.yaml:1600
  - - "मैं समझ रही हूँ।"
  + - "मैं समझ {g:रही|रहा} हूँ।"
lead_qualification.yaml:1607
  - - {id: ack_4, tone: warm, text: {normal: ["समझ गई"]}}
  + - {id: ack_4, tone: warm, text: {normal: ["समझ {g:गई|गया}"]}}
lead_qualification.yaml:1634
  - - "मैं SolarSquare की AI assistant हूँ, आपकी बात हमारी team तक पहुँचाती हूँ।"
  + - "मैं SolarSquare {g:की|का} AI assistant हूँ, आपकी बात हमारी team तक {g:पहुँचाती|पहुँचाता} हूँ।"
lead_qualification.yaml:1635
  - - "जी हाँ, मैं SolarSquare की AI assistant हूँ। आपकी बात expert तक पहुँचाना मेरा काम है।"
  + - "जी हाँ, मैं SolarSquare {g:की|का} AI assistant हूँ। आपकी बात expert तक पहुँचाना मेरा काम है।"
```

## Library rows to convert (NOT applied: needs Ashwin's OK, then Track D applies via the API)

Non-example rows that are not rejected and are either tagged pari/rohit or feminine first person. Each becomes one row with persona NULL and the slotted text; for the pair, the rohit row is dropped. All 14 pass the validator and render back to the current text. Export: voice-agent/data/exports/library_slotted_TECH90.jsonl (git-ignored).

| action | keep id | drop id | type | slotted text |
|---|---|---|---|---|
| slot | bfd14adeefcd |  | annoyance | माफ़ कीजिए, मैं कोशिश {g:करूँगी|करूँगा} कि वही सवाल दोबारा न पूछूँ। |
| slot | d5d7e430f025 |  | are_you_ai | जी हाँ, मैं SolarSquare {g:की|का} AI assistant हूँ। चाहें तो हमारे expert आपको call कर सकते हैं। |
| slot | f803046f24ea |  | contact_us | आप SolarSquare की website या helpline से संपर्क कर सकते हैं, और मैं आपकी जानकारी हमारी team तक पहुँचा {g:देती|देता} हूँ. |
| slot | e9853b5936ad |  | contact_us | SolarSquare की website या helpline पर संपर्क कर सकते हैं, मैं भी आपकी बात team तक पहुँचा {g:दूँगी|दूँगा}. |
| slot | e460526a79ed |  | contact_us | SolarSquare की website या helpline पर संपर्क कीजिए, मैं भी बात पहुँचा {g:दूँगी|दूँगा}. |
| slot | 1d488a6e2cd8 |  | contact_us | SolarSquare की website या helpline पर संपर्क कीजिए, मैं भी बात पहुँचा {g:दूँगी|दूँगा}. |
| merge pair | a0cfff8a859e | 0249367c9fc6 | not_interested | समझ {g:सकती|सकता} हूँ. Visit free है और बिना commitment की, अगर चाहें तो एक बार देख लीजिए. |
| slot | 42628d506ba1 |  | not_interested | समझ {g:सकती|सकता} हूँ जी। चाहें तो एक बार free visit से देख लीजिए। |
| slot | 547994bc8de5 |  | not_interested | समझ {g:सकती|सकता} हूँ। चाहें तो एक बार free visit से देख लीजिए। |
| slot | 54b8ed6bbd1d |  | price | समझ {g:सकती|सकता} हूँ. EMI और financing के options भी हैं, और visit पर expert आपको सब साफ़ बता देंगे. |
| slot | 6f7b41f267d6 |  | price | समझ {g:सकती|सकता} हूँ जी। EMI और financing के options भी हैं। |
| slot | 1506a909d818 |  | price | समझ {g:सकती|सकता} हूँ। Financing के options से शुरू में कम पैसे लगते हैं, terms expert बताएँगे। |
| slot | d0b23d4470f9 |  | trust | समझ {g:सकती|सकता} हूँ. हमारी team पूरा process खुद देखती है, और visit free है, तो आप खुद देखकर भरोसा कर सकते हैं. |
| slot | d2b8b527eeb1 |  | trust | समझ {g:सकती|सकता} हूँ। Visit free है, आप खुद देखकर भरोसा कीजिए। |
