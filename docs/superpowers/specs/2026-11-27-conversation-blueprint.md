# Conversation blueprint (script 5.0.0)

**Why this exists.** Ashwin tested 4.0.0 and said: "the script is still as bad as the first version; questions feel out of place or out of order; maybe you took a checklist and used it as is." This doc works out where each question sits in good human calls, what triggers it and how it is framed. Script 5.0.0 is rewritten to follow it.

**Data.**
- 1,680 Hindi tele-calls, masked text, used read-only. Labels come from `turn_labels` (agent acts and customer labels).
- The house-name question has no label, so it was found by a text pattern (घर/property … किसके नाम).
- Order was measured on fresh calls only.
- **Reference set:** 105 fresh calls that are Hot, or from a top-quartile agent and not Cold.
- **Contrast set:** 228 Cold fresh calls.

**Caveats.**
- Labels are sparse: a fresh call often already has some facts from the lead form, so not every question is asked in every call.
- Read the numbers as directions, not exact rates.

## 1. When each topic comes up (reference calls)

"Asked in" is the share of calls where the topic appears. "Position" is its first appearance as a share of the call. "Turn" is the median agent-turn index of that first appearance.

| topic | asked in | position | turn | what comes right before it (agent) |
|---|---|---|---|---|
| identity check | 44% | 6% | 2 | greeting |
| enquiry hook | 69% | 10% | 4 | self-intro |
| **visit pitch** | 73% | **16%** | **5** | enquiry hook (31 of 77) |
| expert / other pitch | 29-45% | 31-34% | 10 | the visit pitch |
| **timeline** | 31% | 44% | **10** | the visit pitch, an answered question |
| roof | 46% | 36% | 12 | the meter or bill question |
| **slot offer** | 50% | **50%** | 13 | back to the thread, timeline, pitch |
| meter / ownership | 27% | 38% | 14 | the bill question |
| **bill** | 41% | 39% | 15 | slot confirm, pitch, rebuttal |
| property | 32% | 44% | 16 | the roof question |
| area | 15% | 47% | 18 | **the roof question (11 of 15)** |
| house name | 15% | 59% | 18 | roof, property, bill |
| **location / pincode** | 45% | **60%** | **22** | **slot confirm, slot offer** |

## 2. Order between questions (reference calls, both questions asked, n ≥ 8)

- **Bill comes first:** before meter 89% of the time, before roof 76%, before property 70%.
- **Area always follows roof:** 14 of 14.
- **House name comes late:** after bill 90%, after property 80%, after roof 70%.
- **Location comes last:** after roof 71%, after bill 72%, after property 69%, after timeline 71%. It also comes **after the slot offer in 22 of 31 calls**, so humans book first and take the address afterwards.
- **Pitch and timeline:**
  - The visit pitch is **its own turn**: 0 of 77 pitch turns carry a question.
  - About a third of pitch turns end with a check ("…theek hai?").
  - The first question after the pitch is most often timeline or availability ("kab available rahenge?").
- **Cold calls** are looser. Location comes before the slot in 16 of 31, and 43 of 121 never pitch the visit at all.

## 3. Clusters and pace

- **Questions per minute:** 1.07 in reference calls, 0.49 in Cold calls. Cold calls drift and don't progress.
- **Talk between questions:** a median of 12 agent words (p25 4, p75 36). 40% of questions come back to back, with 8 words or fewer between them. So back-to-back questions are normal; what sounds mechanical is the wording, not the pace.
- **Pairs that come back to back:** roof → area, bill → roof, roof → property, meter → roof. Location is asked twice in a row: city, then the street or pincode.

## 4. How questions are framed (reference agents, masked)

- **Short and direct, often yes/no or tag-style:** "RCC chhat hai?", "Aapka khud ka ghar hai?", "Permanent meter laga hai?", "Bill kitna aata hai aapka?", "Square feet kitna hoga?", "Pin code hai aapka?".
- **Meter and house asked together:** "Meter property aapke naam pe hai?", "Property ka naam aur meter ka naam…". Ownership is one question.
- **A statement before the question in 35-47% of cases.** It is the echo or a remark on the last answer, not a reason formula. The 4.0.0 openers "उसके लिए," / "और subsidy के लिए," / "Design के लिए," / "और सही team के लिए," do not appear in human calls.

## 5. Conditional asks

- **House name after the meter answer:**
  - meter in someone else's name: humans asked about the house in **3 of 66** calls;
  - meter in the customer's own name: 5 of 50.
  - So the house-name question is not a standard follow-up. 4.0.0 asked it right after the meter, which is the out-of-place question Ashwin heard.
- **Area** is asked only right after the roof answer, never on its own later.
- **Finance** is pitched in 10% of reference calls, late (59%), and mostly when price came up. It is not a standing question.

## 6. The blueprint (the stage graph for 5.0.0)

```
greet / identity
  → intro + enquiry hook ("आपकी solar की enquiry आई थी न?")
  → PITCH as its own turn, ending with a check ("…design बनाएगी। ठीक रहेगा?")   [wait for the reply]
  → timeline ("तो solar कब तक लगवाने का सोच रहे हैं?")
  → bill ("अच्छा। और महीने का बिल कितना आता है?")
  → ownership, ONE question ("ठीक है। घर और meter किसके नाम पर हैं?")
        └ only if the house owner is unclear: ask_name_match ("और घर किसके नाम पर है?")
  → property ("अच्छा। और घर independent है, या apartment में?")  → NOC / tenant flow if needed
  → roof type + size together ("अच्छा। छत पक्की है या टीन की, कितनी बड़ी?")
  → SLOT (about half the call): "ठीक है, तो visit रख लेते हैं। कल सुबह, दोपहर या शाम?"
  → address AFTER the slot ("और घर किस शहर में है, pincode क्या है?")
  → recap + WhatsApp + "कुछ पूछना है?"
finance: only when price or EMI comes up (FAQ / rebuttal), never a standing question
detours: answer, then the pending question in its return wording (unchanged from 3.x)
```

- **Lead-ins:** the echo or ack of the last answer ("अच्छा।", "ठीक है।", "अच्छा, 20 by 50.") followed by a short direct question. There is no reason clause by default. A reason is given only when the customer asks why.
- **One risk for Track A:** with the address after the slot, a non-serviceable pincode is found only after booking. Humans live with this, because a sorry and a callback is rare and cheap. Track A could check serviceability when the city comes up earlier in the call, and say sorry before the close.

## 7. Ashwin's 4.0.0 call against 5.0.0

The customer answers are taken from the record. The 5.0.0 column is how the new order and lines would run it. The two bugs Track A is fixing are marked *(fix)*.

| # | 4.0.0 (what the bot said) | customer | 5.0.0 (how it would run) |
|---|---|---|---|
| 1 | हेलो, नमस्ते! क्या मेरी बात Ashwin जी से हो रही है? | जी हां। | same |
| 2 | मैं Pari बात कर रही हूँ SolarSquare से। आपकी solar की enquiry आई थी न? | हाँ। | same |
| 3 | बढ़िया जी। पहली free visit में छत देखकर design बनता है। **+ उसके लिए, महीने का बिल लगभग कितना आता है?** | (answers the bill) | बढ़िया। पहले एक free visit होगी, team छत देखकर design बनाएगी। **ठीक रहेगा?** (the pitch gets its own reply) |
| 4 | — | (हाँ, ठीक है) | तो solar कब तक लगवाने का सोच रहे हैं? |
| 5 | (timeline came 9th) | 2 महीने के अंदर… EMI भी जानना है | अच्छा। और महीने का बिल कितना आता है? *(EMI noted for the expert, or answered from emi_available)* |
| 6 | **और subsidy के लिए,** सरकारी meter किसके नाम पर है? | 3 से 4000 / मेरे पापा के नाम पे | अच्छा, तीन हज़ार के आस-पास। ठीक है। **घर और meter किसके नाम पर हैं?** |
| 7 | **और घर भी आपके ही नाम पर है?** (an extra question) | पापा के नाम पे | — (one question covered both) |
| 8 | **Design के लिए,** छत पक्की या टीन की, कितनी बड़ी? | | अच्छा। और घर independent है, या apartment में? |
| 9 | और घर independent है न, या apartment में? | Independent | अच्छा। छत पक्की है या टीन की, कितनी बड़ी? |
| 10 | **और सही team के लिए,** शहर और pincode क्या है? (before the slot) | पक्की, 20 by 50 | अच्छा, 20 by 50. ठीक है, तो visit रख लेते हैं। कल सुबह, दोपहर या शाम? |
| 11 | और कब तक लगवाने का सोचा है, EMI भी जाननी है? | अगले 3 दिन available नहीं | *(fix)* the next free day after 3 days, not tomorrow again |
| 12 | वो expert visit पर बताएँगे। पहली visit कल सुबह, दोपहर या शाम? | 10 दिन बाद / दोपहर | सोमवार, 7 दिसंबर…, दोपहर → recap |
| 13 | (slot recap) | बैंगलोर, 560093 | और घर किस शहर में है, pincode क्या है? → अच्छा, बैंगलोर से हैं आप! |
| 14 | Team WhatsApp पर confirm करेगी… कुछ पूछना है? → **goodbye** | जी हां | *(fix)* "बताइए" and the question is heard |

**What changes in how it sounds:**
- The pitch gets a reply, so the customer agrees to the visit before any question comes.
- Timeline comes first as the interest check, which is where humans put it.
- There are no "X के लिए," formulas.
- The house name is not a separate question.
- The address follows the booking, the way a real booking goes.
- The question count drops by one, because the house-name question is merged and the pitch check is added.

## 8. Branch-outs: which of our turns make the customer ask or object, and are we covered?

**Method.** All 1,680 tele-calls. For each agent act, I looked at the labels on the next customer turn and counted:

- **answer:** the customer answered;
- **branch:** a question, objection or intent label;
- **unlabelled:** neither. This is 26-41% of turns, mostly short acknowledgements.

"Returned" is the call_flows measure: the call got back to a main-thread item later. It is high almost everywhere, because humans nearly always come back. I listed every branch that is either at least 10 occurrences or at least 1% of that act's responses.

**Coverage key.** (a) we recognise it (bank topic or objection examples, including Roman phrasings), (b) we have an approved reply, (c) we can come back to that stage (a `return` variant).

**Main finding.** Questions rarely start a branch; pitches and the hook do.

| our turn | n | answered | branched | unlabelled |
|---|---|---|---|---|
| **pitch_visit** | 1461 | 40% | **18.3%** | 41% |
| **enquiry hook** | 954 | 41% | **14.3%** | 44% |
| pitch_expert | 391 | 30% | 12.3% | 57% |
| pitch_subsidy | 176 | 31% | 11.4% | 57% |
| pitch_finance | 120 | 28% | 8.3% | 63% |
| timeline | 577 | 59% | 8.0% | 33% |
| slot offer | 911 | 51% | 7.8% | 41% |
| roof type | 797 | 66% | 4.1% | 30% |
| bill | 527 | 66% | 3.8% | 30% |
| area | 355 | 65% | 3.4% | 31% |
| address | 819 | 59% | 3.3% | 37% |
| noc | 116 | 60% | 2.6% | 37% |
| property | 506 | 71% | 2.0% | 27% |
| ownership / meter | 321 | 73% | 1.6% | 26% |
| close | 453 | 14% | 2.0% | 84% |

### Per turn: frequent branches and our coverage

**pitch_visit (18.3% branch)**

| branch | n (% of responses) | returned | (a) recognise | (b) reply | (c) return to pitch |
|---|---|---|---|---|---|
| intent:hurry | 36 (2.5%) | 34/36 | ✅ objection examples | ✅ brisk mode | ✅ (new) |
| objection:think_later | 34 (2.3%) | 34/34 | ✅ | ✅ rebuttal_think_later | ✅ (new) |
| question:visit_free | 34 (2.3%) | 34/34 | ✅ (Roman phrasings added) | ✅ | ✅ (new) |
| intent:repeat | 26 (1.8%) | 25/26 | ✅ | ✅ brisk/repeat | ✅ |
| question:visit_what | 22 (1.5%) | 22/22 | partial → ✅ (Roman phrasings added) | ✅ | ✅ (new) |
| objection:price | 19 (1.3%) | 18/19 | ✅ | ✅ rebuttal_price | ✅ (new) |
| question:price_total | 18 (1.2%) | 17/18 | ✅ | ✅ (defers to the expert visit) | ✅ (new) |
| objection:trust | 15 (1.0%) | 15/15 | ✅ | ✅ | ✅ (new) |
| objection:roof_safety | 12 (0.8%) | 12/12 | ✅ | ✅ | ✅ (new) |

**Gap fixed:** in 5.0.0 the pitch ends with its own check, so a detour at the pitch needs a way back to that check. pitch_visit had no `return` variant and now has two: "तो एक free visit रख लें, ठीक रहेगा?" and "तो पहले free visit से शुरू करें, ठीक है?".

**enquiry hook (14.3%)**

- repeat 17 (1.8%), think_later 16, company_background 13, hurry 13, price_total 10, price 10. All 17/17 to 10/10 returned.
- Coverage: ✅ all three. intro has a `return` variant, and the bank and rebuttals cover company, price and think_later.

**pitch_expert / pitch_subsidy / pitch_finance (8-12%)**

- company_background 7, repeat 6, subsidy_amount 4 (3/4 returned), price_total 2-4, price 2-3.
- Coverage: ✅. subsidy_amount defers (a Roman phrasing was added), and price and company are covered.
- In 5.0.0 these pitch pieces are reason clauses inside answers and rebuttals, not standalone pitch turns, so they rarely start a branch.

**timeline (8.0%)**

- visit_free 13 (2.3%), repeat 7, think_later 7. All returned.
- Coverage: ✅ (a) and (b). (c) ask_timeline has `return` and `brisk`.

**slot offer (7.8%)**

- visit_free 17 (1.9%), think_later 13 (1.4%), hurry 10 (1.1%). All returned.
- Coverage: ✅. close_offer has `return` and `brisk`, and think_later goes through rebuttal and then close_offer return. A "not now" here goes to the callback path (callback_offer_time).

**roof (4.1%), bill (3.8%), area (3.4%), address (3.3%), property (2.0%), ownership (1.6%)**

- The only frequent branch is **repeat**: 20 at roof (2.5%), 7 at property, 4 at area.
- Coverage: ✅. All of these have `repeat` or `brisk` wording (Track A F14) and `return`.

**close (84% unlabelled)**

- The close is mostly "ok" / "thank you".
- Ashwin's questions loop (any_more_questions, invite_question) covers a yes at "कुछ पूछना है?".

### Flow gaps for Track A

1. **The pitch is where most detours start.** After any detour at pitch_visit, come back with pitch_visit's `return` variant, the check, not the next question. The customer hasn't agreed to the visit yet.
2. **think_later at the slot offer (1.4%).** The rebuttal, then close_offer `return`, once. A second "think later" goes to callback_offer_time. This is probably already the case; please confirm.
3. **visit_free asked at the timeline or slot step:** answer it, then come back with that stage's `return` variant. It's a bank answer, so no new code should be needed.

### Content added in 5.0.0 for branch-outs

- pitch_visit `return`: two variants.
- Bank rows with Roman phrasings added, now tagged `script: 5`:
  - visit_what: "visit mein kya hoga", "engineer aake kya karenge", "visit mein kya dekhenge";
  - subsidy_amount: "subsidy kitni milegi", "kitna subsidy milta hai", "sarkar kitna paisa deti hai";
  - visit_free: "free hai kya visit", "visit ka paisa lagega kya".
- No new rebuttal wording was needed: every frequent objection already has a reply drawn from the best human replies (findings §4).

## 9. What 5.0.0 changes (content/v5)

- **Rewritten lines:**
  - pitch_visit (its own turn, ending with a check);
  - ask_timeline (new after_pitch);
  - ask_bill (new after_timeline);
  - ask_meter (now the ownership question for house and meter);
  - ask_name_match (only when unclear);
  - ask_property (after_meter);
  - ask_roof_combo (after_property);
  - close_offer (after_roof, with no second explanation of the visit);
  - ask_location (after_slot, asked as the visit address).
- **Flow block:** `house_after_meter: false`. The order and lead-in proposal sits as comments for Track A to turn into flags: order, pitch_own_turn, location_after_slot, timeline_alone.
- **Unchanged:** the banks, rebuttals, tenant lines and the honest call_recorded answer, all carried over from 4.0.0.
- **Checks:** validator 0 violations; 6.1% of variants contain जी.

## 10. A richer pitch (5.1.0)

**Method.** I took the pitch_* agent acts in the reference fresh calls (105) and the Cold fresh calls (228), and split each one into SOP sections by keyword. "Branch" and "negative" describe the customer's next turn.

| section | reference calls | where (share of the call) | what comes before it | branch / negative | how humans word it (masked) |
|---|---|---|---|---|---|
| expert, two-step visit | **49%** (Cold 32%) | 24% | the enquiry hook | 17% / 4% | "engineer measures, design is made, then the consultant explains cost, quotation, subsidy" |
| credibility | 16% (Cold 13%) | 18% | the visit pitch | 22% / 0% | "guarantee, warranty, insurance, the expert will tell you" plus panel brands |
| subsidy | 14% (Cold 8%) | 38% | mid-call, often the ownership answer | 0% / 12% | "if the property and meter are in your name, you get subsidy" (amounts quoted, which we can't use) |
| zero upfront / EMI | 10% (Cold 7%) | 53% | answering price | 0% / 10% | "loan facility", "EMI" (often with figures we can't use) |
| GST | 2% | 16% | — | — | almost never pitched |

**Placed in 5.1.0, wording only, using only facts from the KB and the fact sheet:**
- **pitch_visit, two-step version:** "बढ़िया। पहले free visit में team छत देखकर design बनाएगी, फिर expert खर्च और subsidy समझाएँगे। ठीक रहेगा?" The source is the LRM PITCH: the second visit explains size, pricing, EMI and subsidy.
- **pitch_visit, credibility variant:** "SolarSquare design से service तक सब खुद करती है। Free visit में छत देखकर design बनेगा, ठीक है?" The source is the fact sheet's end_to_end line. It has no figures.
- **Zero upfront and EMI, around price only:**
  - rebuttal_price: "समझ सकती हूँ। Financing के options से शुरू में कम पैसे लगते हैं, terms expert बताएँगे।"
  - a new bank topic, low_upfront.
  - The source is KB §11, which lists financing and plans that reduce upfront payment and says never to promise zero upfront.

**Not stated; for Ashwin to confirm:**
1. **GST rate cut:** the KB has no current fact. The bot defers, via gst_question.
2. **Zero upfront for everyone:** the KB forbids promising it.
3. **Credibility figures** (25,000+ customers, 31 cities, since 2015): the KB marks these as website claims that "may change".

**6.0.0 candidate (flow):** say the subsidy line after an ownership answer that names the customer themselves, the way humans tie it to ownership. That needs a conditional ack.

## 11. The price ladder (6.0.0) and Ashwin's call 20261127-041955-4416

| # | customer (Ashwin) | 5.0.0 said | 6.0.0 would say |
|---|---|---|---|
| 1 | लगवाने से पहले मुझे cost जानना था | rebuttal_price "EMI और financing के options भी हैं" + the timeline again | **price_bridge_ask:** "Cost system के size पर है। आपका बिल कितना आता है, उससे size बता दूँ?" |
| 2a | (gives the bill, e.g. "3-4 हज़ार") | — | **price_size_estimate:** "{bill} के बिल पर लगभग चार kW लगता है। Subsidy अठहत्तर हज़ार रुपये तक हो सकती है, price expert बताएँगे।" Then back to the pending question. |
| 2b | "पैसा कितना लगता है, वो बताइए" (asks again, no bill) | ask_bill → "आप मेरी बात समझ नहीं रही" | **price_quote_callback:** "Exact quote छत और design के बाद बनता है। Expert से quote के साथ call करवा दूँ?" A yes goes to the callback, "Call Back - Expert". |
| 3 | "estimate तो बता सकते हैं ना" (third ask) | question_noted + ask_bill again | **price_handover_offer:** "मैं समझ रही हूँ, आपको price चाहिए। Expert आपको call करके बताएँगे, कब ठीक रहेगा?" |
| 4 | "मुझे बात नहीं करनी" | ask_bill again, then handover | **refuse_close:** "ठीक है, माफ़ कीजिए परेशान किया। आपके समय के लिए धन्यवाद!" No more questions. |
| — | "आप मेरी बात समझ नहीं रही" (a complaint) | apology + the bill question again | Track A's patch: no handover; the price ladder answers the question that was actually asked |

**Rules.**
- No price answer is ever given twice.
- The bill is asked at most once, as the size bridge, and never again once it's known.
- Numbers never appear in the line text:
  - **{kw}** comes from the KB §8 published examples. It is said as "लगभग", because the KB calls them examples.
  - **{subsidy_cap}** is a value in the flow block that Ashwin approves. It is said as "तक हो सकती है", because KB §10 forbids guaranteeing an amount.
- **price_range** stays unused until Ashwin approves per-kW ranges.

## 12. Objections and questions: what humans reply, and does the customer move on?

**Method.**
- **Concerns:** every customer turn labelled objection:<type> or question:<topic> across 1,680 calls, 1,763 concerns in all.
- **Reply:** the next agent turn.
- **Satisfied** means the customer's next 1-2 turns move on: an answer, agreement, or neutral or positive sentiment.
- **Not satisfied** means one of: the same concern again, annoyance or not-interested, negative sentiment, or the call ending.
- **"Top agents"** are the top quarter of sales consultants (30 with ≥10 calls).
- **Caveats:** the labels are noisy, and in follow-up calls "trust" is often a complaint about a missed visit, not doubt about the company.

### (a) Satisfaction by topic

| topic | n | satisfied | top agents | why not satisfied |
|---|---|---|---|---|
| question:visit_free | 218 | 81% | 84% | repeated 20, negative 19 |
| objection:think_later | 193 | 73% | 70% | negative 25, repeated 19 |
| **objection:price** | 177 | **59%** | 54% | **negative 42**, repeated 20 |
| question:price_total | 162 | 73% | 58% | negative 18, repeated 18 |
| **objection:trust** | 147 | **40%** | **62%** | negative 52, repeated 24 |
| objection:roof_safety | 98 | 74% | 71% | negative 18 |
| question:company_background | 94 | 74% | 67% | repeated 12 |
| question:visit_what | 85 | 85% | 82% | |
| question:system_size | 58 | 79% | 60% | |
| **objection:not_interested** | 52 | **44%** | 30% | repeated 12, negative 10 |
| question:subsidy_amount | 40 | 70% | — | |
| question:city_coverage | 29 | 79% | — | |
| question:on_grid_basic | 26 | 58% | — | negative 8 |
| objection:competitor | 22 | 68% | — | |

### Reply approaches by satisfaction

**price (177).**

| approach | n | satisfied |
|---|---|---|
| **size bridge** (asks the bill / units / kW) | 14 | **86%** |
| a figure or range | 22 | 77% |
| expert or visit deflection | 32 | 66% |
| EMI | 3 | 33% |
| other | 111 | 53% |

**price_total (162).**

| approach | n | satisfied |
|---|---|---|
| **size bridge** | 18 | **83%** |
| expert / visit | 65 | 71% |
| figure | 28 | 68% |

**trust (147).**

| approach | n | satisfied |
|---|---|---|
| "see it yourself at the visit / the expert will show you" | 15 | 53% |
| empathy alone | 18 | 33% |

Top agents reach 62% overall. Their satisfying replies give a concrete next step (a time, or who is coming), not a reassurance.

**think_later (193).**

| approach | n | satisfied |
|---|---|---|
| free / no commitment | 6 | 83% |
| what happens at the visit | 17 | 71% |
| a concrete day | 31 | 61% |
| asking the reason | 3 | 0% |

**not_interested (52).** Asking the reason gets 25%. The satisfying human replies ask softly about the future ("फ्यूचर में कुछ planning है?").

### (b) Pricing deep-dive

- **Do humans quote a price?** In 50 of 339 price concerns (15%), the reply contains a figure. This is an upper bound, because the pattern also catches times, units and dates.
  - The real quotes are per-kW or per-system ranges: "per kilowatt 60 se 75 hazaar", "70 to 80 thousand per kW, approx", "3 kW 2 lakh se shuru", "2 se 3 lakh 3 kilowatt ka".
  - The ranges differ from agent to agent.
  - Almost all come from other agents: 44 of 50 quotes. Top agents gave 6.
- **Satisfaction:** 72% when a figure is given, against 65% without one.
- **What works best:** the size bridge (asking the bill, then talking size) satisfies most often (83-86%), more than a figure (68-77%) or a deflection to the expert (66-71%).
- **What this means for 6.0.0:** it already does what the data supports. price_bridge_ask comes first, then price_size_estimate (size plus the subsidy cap), and only then the quote callback. There is still no price figure, because the human ranges are inconsistent and not in the KB. `price_range` stays unused until Ashwin approves a range.

### (c) Export for Track B (training only on replies that satisfied the customer)

- 1,763 triples (concern → reply → satisfied), 1,257 of them satisfied. The text is masked.
- Fields: call_id, turn_idx, concern_kind, topic, concern_text, reply_text, reply_acts, satisfied, reason, lead_class, agent_tier, call_kind, source.
- The file is voice-agent `data/exports/concern_replies.jsonl`, which is git-ignored and never committed.
- Track D owns the database, so they create the `concern_replies` table and load the file. Nothing was written to Postgres from here.

### Proposed wording for the next minor (6.1.0)

KB facts only, in Pari's voice.

1. **rebuttal_not_interested, new variant:** "कोई बात नहीं। आगे कभी solar का सोचें, तो मैं बाद में call करूँ?" This turns a hard "no" into a soft future callback, the way satisfying humans do. Track A: a yes goes to callback_offer_time, a no goes to refuse_close.
2. **rebuttal_think_later, keep "free / no commitment" first.** It satisfies 83% of the time. Never ask "क्यों?", which satisfied 0% (n=3).
3. **rebuttal_trust:** replace the "हमारे बहुत से customers संतुष्ट हैं" variant, which reassures without giving anything concrete, with a concrete next step: "आपकी बात सही है। Visit पर team आएगी, आप उनसे सब पूछकर ही तय कीजिए।"
4. **Price:** no change beyond 6.0.0. The size bridge is already first.

## 13. Concern ladder (7.0.0)

Ashwin: "objection handling is the main part; if we don't handle the customer's questions and objections we lose the customer."

**How it works.** For each topic:
- **Step 1** is the reply style that satisfied customers most often in human calls (§12). It comes from rebuttal_<type> or the FAQ/bank answer.
- **Step 2** is `deep_<topic>`: a different, deeper reply for when the same concern comes back.
- **Step 3** is `expert_callback_offer`.
- After steps 1 and 2, the pending question follows in its `return` wording, so the call gets back on track.
- **Limits:** every line is at most two sentences of 18 words or fewer, uses KB or fact-sheet facts only, and has no figures.

| topic | step 1 (what satisfied most) | step 2 (deep_*) |
|---|---|---|
| trust | a concrete next step: "Visit पर team आएगी, आप उनसे सब पूछकर ही तय कीजिए" (top agents 62%) | end-to-end and the IIT Bombay-approved structure, see it at the visit |
| not_interested | rebuttal (free, no commitment, just information) | offer_callback_later (a soft future callback) |
| think_later | free / no commitment (83%) | "the information you need to decide comes at the visit, with the quotation" |
| ask_family | only the roof needs showing at the first visit | the family can sit in, and the consultant explains the quotation to everyone |
| roof_safety | the structural check before installation | the structural assessment plus the IIT Bombay mounting, and the consultant checks the roof |
| maintenance | after-sales service, cleaning, health checks | the app shows generation; the care is the team's job |
| monsoon | less power in rain, but it still generates | the grid connection stays, and the consultant explains the yearly picture |
| competitor | compare, and see our free design too | our quotation also comes at the first free visit, so compare them side by side |
| subsidy | help with the paperwork; eligibility is set by government rules | the exact subsidy for your house is worked out at the first visit |
| EMI / finance | financing options are available | financing lowers the upfront amount; the consultant explains the terms |
| visit_what / visit_free | free, survey plus quotation | free; you decide afterwards; no commitment |
| warranty / panel life | it depends on the system and the plan | it differs by component and plan, and the consultant explains it |
| installation time | can be done in a day once the design is approved | the full timeline is given after the roof survey |
| company / "where are you calling from" | SolarSquare does rooftop solar from design to maintenance | "मैं SolarSquare की तरफ़ से…" plus the Experience Centres |
| hurry / busy | the brisk wording, then the callback | "just tell me a visit time; the consultant handles the rest" |
| price | the 7.0.0 price ladder (§11 / changelog) | — |
