# Script v2: a conversation, not a questionnaire

Status: rev 3, approved by Ashwin (Q1-Q3: yes) after review rounds 1-2 (coordinator notification-f8, Track A platform-9c). Ashwin approves before anything goes live.
Ticket: TECH-46 (epic TECH-45), pending Ashwin's confirmation. Script version: 2.0.0.
Files (2.0.0 lives next to the live script, so nothing changes until it is imported and made live):
- content/v2/lead_qualification.yaml (2.0.0 + changelog)
- content/v2/objections.yaml (rebuttal/reassure rows tagged `script: 2`)
- content/v2/questions.yaml (all rows tagged `script: 2`, answers ≤18 words)

content/lead_qualification.yaml stays 1.0.0: the script store seeds it as the live 1.0.0, and the tests pin it.

## 1. Why

Ashwin: the current script "doesn't make sense and is not a free flowing conversation". It is a form read aloud:
greet → intro → ask_open → pitch block → permission → bill → meter → roof → property/NOC → location → summary → slot → questions → goodbye.

The four test calls on 26 Nov (063c, 8ed1, 6b4f, 4647) show:
- **The open question fails.** "आप solar के बारे में क्या सोच रहे हैं?" got "कुछ नहीं" in 2 of 4 calls. In 8ed1 it was then treated as a refusal and the call ended.
- **The motive is ignored.** In 4647 the customer gave one ("bill कैसे घटे"). The bot replied with a deferral FAQ and then asked the open question again ("अरे फिर से").
- **The pitch is a 30-word block** before any rapport, followed by a yes/no permission question that carries no information.
- **Questions are bolted together** with "और…". Only one meter variant gives a reason for asking.
- **The summary reads the form back,** and the close recap is 45 words in one breath.
- **Detours do not return** to the thread.

347 real human calls (Hot and the best Moderate calls compared with Cold; appendix) show:
- **Turns are short.** About 12 words, one idea each. The pitch is split into 2-3 short turns.
- **Agents open with a yes-able enquiry hook,** not an open question. Motivation is almost never asked outright; when the customer offers it, the agent uses it.
- **The pitch is the reason for the call,** and permission is implicit ("कुछ चीज़ें confirm करनी थीं").
- **Questions are merged tag-questions with an echo.** A reason is given once or twice per call, mostly at meter/ownership.
- **Detours are short,** with a hard return ("तो इसीलिए हम meeting करा देते हैं", "बट मीटर प्रॉपर्टी सेम नाम पर है ना?").
- **Weak calls** dump the pitch first, re-ask, refuse the customer's question twice, and say "baad mein" without a time. Good agents propose a time.

## 2. Goals, non-goals, anti-goals

Goals:
- **One human conversation.** The customer's words steer the order, every question follows from the last answer, and every detour comes back to the thread.
- **The same SOP facts collected and the free visit booked.** Same gates, same outcomes, same fields.
- **Fewer, shorter turns.**
  - A cooperative booking takes about 9-10 bot turns (call 063c took 14).
  - A bot turn that doesn't end the call is at most **2 utterances, each ≤18 words, ≤30 words together**, before the customer gets the floor back.

Non-goals:
- No change to the SOP rules, the gate order or the outcomes (`rules.py`, `STAGES`/`TOPICAL` order).
- No change to the NLU, the Natural mode responder or TTS.

Anti-goals:
- The same thing asked twice.
- A pitch of more than one sentence per turn.
- Pushing after a clear no.
- Any price, saving or subsidy figure, or any claim not in the KB/fact sheet.
- The bot saying the call is recorded.
- Gendered "sir/ma'am". Good human agents use it, but the bot cannot know the customer's gender from a name, so it uses "जी".

## 3. Approaches considered

| | Approach | Trade-off |
|---|---|---|
| A | Reword lines only | Cheap, but the shape stays a questionnaire. It does not answer Ashwin's complaint. |
| **B (chosen)** | Reshape the thread: hook → pitch as the reason → questions with echo, reasons and returns → the expert visit inside the close offer | Moderate code. It reuses the variant mechanism (`lines.line()` falls back to `normal`) and the topic-aware scan. |
| C | Natural mode everywhere | Most fluid, but slower, riskier on facts and gender, and harder to approve line by line. |

Round-1 decisions:
- No reorder: the chain stays bill → meter → roof → property/NOC → location. The reorder would cost about 24 test files plus personas, and the gate order depends on it.
- No meter+house merge, because the parser can't split two owners. `ask_meter` carries the subsidy reason; the house ask stays as today.

## 4. Principles

1. **≤2 utterances per bot turn, each ≤18 words, ≤30 words together** (call-ending replies exempt). The turn shape is [one of: detour answer > echo ack > pooled ack] + [the question]. Every `ask_*`/`close_offer` variant has exactly one "?" and ≤15 words.
2. **React, then ask.** Echo the customer's fact (`ack_bill`, `ack_city`, `say_back_roof_size`, `ack_roof`). The pooled "अच्छा" is the fallback.
3. **A reason before a question,** in the `normal` variant only. The re-ask uses other words and no reason.
4. **Transitions refer back:** the `after_<stage>` variant of the next question (exact pairs in §7).
5. **Ask only for what's missing.** Volunteered facts are echoed, never asked again. The next item is the missing one nearest the current topic (existing scan).
6. **The pitch is woven in as reasons inside lines,** never a separate block. Each piece is said at most once, because each question is asked once and re-asks drop the clause.

   | Piece | Where |
   |---|---|
   | first free visit: team sees the roof, makes a design | `pitch_visit`, on the turn after the hook |
   | subsidy paperwork help | `ask_meter` normal |
   | second visit: expert gives full information | `close_offer` normal |
   | EMI / financing | `rebuttal_price`, `ask_finance` |
7. **Every detour ends with a return:** the pending question in its `return` variant.
8. **Polite, never pushy.** One soft rebuttal per worry, existing caps. A plain no is respected.
9. **Few formalities.** "जी" yes. "कृपया", "आपकी जानकारी के लिए बता दूँ" no. "धन्यवाद" only at the close.
10. **Fixed lessons:**
    - The original question plus one reworded re-ask (normal + `reask_prefix`), then `skip_kind`.
    - "कुछ नहीं" is not a refusal.
    - Follow-ups stay on topic (shipped).
    - Polite close at the question cap.
    - "After N days" is a visit day (shipped).
    - English → `language_english_close`.
    - No recording note.
11. **Hard rules:**
    - Pari speaks in the feminine. The customer gets आप and सकते हैं.
    - Devanagari Hindi with Latin product terms.
    - Locked lines keep their meaning.
    - Every claim cites its source in a YAML comment.

## 5. The conversation map

### 5.1 Main thread (bot turns; at most 2 utterances each)

```
T1 greet_identity                         हेलो, नमस्ते! क्या मेरी बात {name} जी से हो रही है?    (locked, unchanged)
T2 intro                                  जी, मैं {agent} बात कर रही हूँ SolarSquare से। आपकी solar की enquiry आई थी न?
T3 pitch_visit[motive] + Q1[after_pitch]  बढ़िया जी। पहली free visit में हमारी team छत देखकर design बनाती है। | उसके लिए, महीने का बिल लगभग कितना आता है?
T4 ack_bill + ask_meter[after_bill]       अच्छा, चार हज़ार के आस-पास। | और subsidy के paperwork के लिए, घर का सरकारी meter किसके नाम पर है?
T5 (ack) + ask_roof_combo[after_meter]    अब छत की बात, पक्की लेंटर वाली है या टीन की, और कितनी बड़ी?
       └ tin → ask_roof_pipe; meter family/other → ask_house_name (as today)
T6 say_back_roof_size + ask_property[after_roof]    (skipped when the property type was heard)
       └ apartment → ask_noc
T7 (ack) + ask_location[after_property|after_roof|after_noc]   और सही team भेजने के लिए, शहर और pincode क्या है?
T8 ack_city + ask_timeline_finance[after_location] और कब तक लगवाने का सोचा है, EMI की जानकारी भी चाहिए?   (Ashwin: yes; skipped when volunteered or brisk)
T10 (ack) + close_offer                   फिर expert पूरी जानकारी देते हैं। पहली visit कल रख दूँ, सुबह, दोपहर या शाम?
T11 close_recap_<n> + close_whatsapp      ठीक है जी, कल शाम चार से छह note कर लिया। | Team WhatsApp पर confirm करेगी, location वहीं भेज दीजिएगा। कुछ पूछना है?
T12 (answers, capped) → goodbye           (locked, unchanged)
```

The gates fire exactly as today, whenever the deciding fact arrives (with `nq_reason_*`, `nq_close` and the confirmation of LLM guesses).

### 5.2 The hook (T2): every answer and its route

| Customer at the hook | Route |
|---|---|
| yes / "haan boliye" / "kaun?" then yes | consent + interested → T3 `pitch_visit` normal + `ask_bill` after_pitch |
| yes + motive | T3 with `pitch_visit` in its `motive_<kind>` variant; the motive picks Q1 (table below) |
| "मेरे बेटे / पापा ने पूछा था" | spoke_with=family, enquirer noted → T3 `pitch_visit` after_family + `ask_bill` after_pitch |
| "उनसे बात कीजिए / वो बाद में" | existing ask_family → callback for the family member |
| "नहीं / मैंने नहीं पूछा / किसने पूछा?" | `enquiry_check`: "जी, इस number से solar की enquiry आई थी। आप घर के लिए सोच रहे हैं?" A yes → T3. A no → `enquiry_denied_close`, outcome **Wrong Number** (the SOP calls this "denied making the enquiry at the very start"). Never a callback. |
| "हाँ पूछा था, पर अभी नहीं चाहिए" | `rebuttal_hook_later` + `ask_continue_ok` ("तो दो-तीन बातें पूछ लूँ?"). This uses up the think_later rebuttal. A yes → `ask_bill` after_pitch. A no → `ask_callback_time` (callback; Future Follow Up when it is far out). |
| busy / driving | F9: `callback_offer_time` ("कोई बात नहीं जी। आज शाम छह बजे call करूँ?") |
| hold / hurry | hold: existing `hold_ok`. hurry: brisk mode, then T3 brisk. Both skip the interest stage. |
| silence | existing `reprompt`, then `intro` once, then `silence_close` |
| English | `language_english_close` (locked) |
| wrong person | existing `ask_who_speaking` → `ask_other_interest` path |

Motive → Q1 and the `pitch_visit` variant:

| Motive heard | `pitch_visit` variant | Q1 |
|---|---|---|
| bill high / खर्च | motive_bill | ask_bill (after_pitch) |
| subsidy / PM Surya Ghar | motive_subsidy (the subsidy piece is spent, so `ask_meter` uses after_pitch, without the reason) | ask_meter (after_pitch) |
| new house / construction | motive_house | ask_roof_combo (after_pitch) |
| neighbour / relative has it | motive_referral | ask_roof_combo (after_pitch) |
| power cuts / backup | motive_powercut (defers to the expert; no battery claim) | ask_bill (after_pitch) |
| none | normal | ask_bill (after_pitch) |

After Q1 the existing scan takes over (bill → meter → roof → …, topic-aware).

### 5.3 Detours and returns

| Detour | Bot turn | Next turn |
|---|---|---|
| FAQ (bank / `faq_*`) | answer (≤2 short sentences) + the pending question in its `return` variant. Mid-call cap of 2, then `question_noted` + return. | |
| Price | `qa_price_total` (defers to the visit) + return. On a repeat: `rebuttal_price` (EMI). The question is never refused twice. | |
| Objection | rebuttal (≤2 sentences, existing caps) + return, or `close_offer` once the facts are in | |
| Follow-up ("ये process?") | stays on the last topic (shipped, 0.5 threshold) + return | |
| Busy | `callback_offer_time` | yes → `callback_confirm` → `callback_close`; a named time → existing `_take_callback`; no → `ask_callback_time` |
| Hold | existing hold lines | resumed answer; a put-aside item is re-asked once before the slot, in its `return` variant (replaces `ask_pending_prefix`) |
| "I don't know" | existing help line or safe default, then `skip_kind` + next question (continue) | |
| "Already told you" | `apology_short` + next question | |
| "N दिन बाद" at the slot | visit on that day (shipped) | `close_recap_day` + `close_whatsapp` |

### 5.4 Brisk mode
- `intro` brisk, `pitch_visit` brisk, every question in its `brisk` variant (after_*/return are never used in brisk mode).
- No timeline or finance asks. Brisk recaps.

## 6. Example conversations (one line per utterance; `|` separates the two utterances of a turn)

### 6.1 Cooperative (9 bot turns)
```
B greet_identity                      हेलो, नमस्ते! क्या मेरी बात Ankita जी से हो रही है?
C                                     जी हाँ।
B intro                               जी, मैं Pari बात कर रही हूँ SolarSquare से। आपकी solar की enquiry आई थी न?
C                                     हाँ, बिल बहुत आता है।
B pitch_visit.motive_bill | ask_bill.after_pitch
                                      जी, बिल की बात समझ गई। पहली free visit में team छत देखकर design बनाती है। | उसके लिए, महीने का बिल लगभग कितना आता है?
C                                     चार-पाँच हज़ार।
B ack_bill | ask_meter.after_bill     अच्छा, चार हज़ार के आस-पास। | और subsidy के paperwork के लिए, घर का सरकारी meter किसके नाम पर है?
C                                     पापा के नाम पे।
B ack | ask_house_name                जी | और घर भी आपके ही नाम पर है?      (meter=family: the house ask, as today)
C                                     घर भी पापा का।
B ask_roof_combo.after_meter          अब छत की बात, पक्की लेंटर वाली है या टीन की, और कितनी बड़ी?
C                                     पक्की लेंटर, 20 by 50.
B say_back_roof_size | ask_property.after_roof
                                      अच्छा, 20 by 50। | और घर independent है न, या apartment में?
C                                     independent.
B ask_location.after_property         और सही team भेजने के लिए, शहर और pincode क्या है?
C                                     Bangalore, 560093.
B ack_city | close_offer              अच्छा, Bangalore से हैं आप! | फिर expert पूरी जानकारी देते हैं। पहली visit कल रख दूँ, सुबह, दोपहर या शाम?
C                                     शाम।
B close_recap_3 | close_whatsapp      ठीक है जी, कल शाम चार से छह note कर लिया। | Team WhatsApp पर confirm करेगी, location वहीं भेज दीजिएगा। कुछ पूछना है?
C                                     नहीं।
B goodbye                             बहुत धन्यवाद जी, आपका दिन अच्छा रहे। नमस्ते!
```
Q1 (approved) adds one turn, `ack_city | ask_timeline_finance`, between the location and `close_offer` (which then uses `after_timeline_finance`): 10 bot turns.

### 6.2 Questions-heavy
```
B intro                               … आपने घर पर solar के लिए पूछा था न?
C                                     हाँ, subsidy मिलेगी क्या?
B pitch_visit.motive_subsidy | ask_meter.after_pitch
                                      जी, subsidy के paperwork में भी हम मदद करते हैं। पहले छत देखकर design बनता है। | उसके लिए, घर का सरकारी meter किसके नाम पर है?
C                                     मेरे नाम पे। loan भी मिलता है?
B faq_emi_available | ask_bill.return जी, EMI और financing के options हैं। Exact terms expert visit पर बताएँगे। | तो बिल पर आते हैं, महीने का कितना आता है?
C                                     तीन हज़ार। पूरा खर्चा कितना आएगा?
B qa_price_total | ask_roof_combo.return
                                      (defers to the visit) | तो छत के बारे में, पक्की है या टीन की, और कितनी बड़ी?
C                                     लेंटर, 1000 square feet. warranty कितनी है?
B question_noted | ask_property.return   (mid-call FAQ cap reached) | तो घर के बारे में, independent है या apartment?
…                                     location → close_offer, as 6.1
```

### 6.3 Objection-heavy
```
B intro                               … आपने घर पर solar के लिए पूछा था न?
C                                     हाँ पूछा था, पर अभी नहीं चाहिए।
B rebuttal_hook_later | ask_continue_ok
                                      कोई बात नहीं जी। Visit free है, बस design देख लीजिए, लगवाना बाद में तय कीजिए। | तो दो-तीन बातें पूछ लूँ?
C                                     ठीक है, पर ये बहुत महँगा होता है।
B rebuttal_price | ask_bill.return    समझ सकती हूँ जी। EMI और financing के options भी हैं। | तो बिल पर आते हैं, महीने का कितना आता है?
C                                     दो हज़ार। बारिश में तो चलेगा भी नहीं।
B rebuttal_monsoon | ask_meter.return जी, बादल या बारिश में भी panels बिजली बनाते हैं, बस थोड़ी कम। | तो meter के बारे में, वो किसके नाम पर है?
…                                     roof, property, location
B (ack) | close_offer                 … पहली visit कल रख दूँ, सुबह, दोपहर या शाम?
C                                     घर में पूछ के बताऊँगा।
B (rebuttal cap of 3 reached → existing callback)   ask_callback_time: ठीक है जी, मैं आपको दोबारा कब call कर सकती हूँ?
```

### 6.4 Busy customer
```
B greet_identity                      हेलो, नमस्ते! क्या मेरी बात Hemant जी से हो रही है?
C                                     हाँ, पर अभी गाड़ी चला रहा हूँ।
B callback_offer_time                 कोई बात नहीं जी। आज शाम छह बजे call करूँ?
C                                     सात बजे करो।
B callback_confirm                    ठीक है, मैं आज शाम सात बजे call करती हूँ, ठीक रहेगा?
C                                     हाँ।
B callback_close                      ठीक है जी, मैंने note कर लिया है और हमारी team आपसे संपर्क करेगी. धन्यवाद!
```
The hurried-but-willing variant ("जल्दी बोलो") runs brisk:
`intro.brisk` → `pitch_visit.brisk | ask_bill.brisk` → `ask_meter.brisk` → `ask_roof_combo.brisk` → … → `close_offer.brisk` → `close_recap_<n>.brisk | close_whatsapp.brisk`.

## 7. Flow behaviours for Track A

F10 and F12 are already shipped (3d14a2c) and out of scope; their tests stay.

| # | Behaviour | Est. |
|---|---|---|
| F1 | **Hook replaces consent + open question.**<br>- `intro` yes → consent + interested; the interest stage is skipped and `ask_open` is never said.<br>- Hold, hurry and "kaun?" at the intro skip interest too (EARLY_STAGES mapping).<br>- The full hook table is §5.2: the "no" path (`enquiry_check` → `enquiry_denied_close`, Wrong Number), the family enquirer (spoke_with=family) and "not now" (`rebuttal_hook_later` + `ask_continue_ok`).<br>- The "ask_open once" test becomes "hook asked once". | <1h + no-path |
| F2 | **Pitch as a non-waiting stage.** Entering `pitch` = `pitch_visit` (variant per F3) + the first question in its `after_pitch` variant, in one reply; `permission=True`. A refusal at the first question goes through the existing global NOT_INTERESTED path. | <1h |
| F3 | **Motive → Q1 + `pitch_visit` variant.** Keyword classes on the hook answer (bill / subsidy / house / referral / powercut). Replaces `_BILL_SAVING` / `say_back_bill_saving`. The interest_note is kept. | <1h |
| F4 | **after_<stage> variants.**<br>- Mood precedence: empathetic/brisk > return > after_<prev> > continue > normal.<br>- When after_*/return exists, the "और…" continue roll is skipped.<br>- Brisk conversion covers after_*/return.<br>- Prev-stage key: roof_type/roof_area/roof_pipe → `roof`; pitch → `pitch`; noc → `noc`.<br>- The one re-ask uses normal + `reask_prefix`, never after_*/return. | ~2h with F5 |
| F5 | **return variant after a detour** (FAQ answer, rebuttal, feedback, generic concern, resumed hold, the pending re-ask before the slot). Replaces `ask_pending_prefix`. | (with F4) |
| F6 | **Drop `summary_before_slots`.** The expert-visit piece now sits inside `close_offer`. | <1h |
| F7 | **Turn cap.** A reply that doesn't end the call is at most 2 utterances (the echo/answer slot + the question). When several lead utterances compete, keep the highest priority: detour answer > `skip_kind`/apology > echo ack > pooled ack. `faq_again_prefix` is dropped when it would be the 3rd. Ending replies are exempt (answer + `questions_cap_close` + goodbye; `nq_reason` + `nq_close`). Content limits: each utterance ≤18 words, ≤30 per reply. | <1h |
| F8 | **Booking close = `close_recap_<n>` (or `close_recap_day`) + `close_whatsapp`.** `close_whatsapp` asks "any questions" itself, so `any_questions` isn't added after a booking. Later prompts use `any_more_questions` as today. | <1h |
| F9 | **Busy → concrete time.**<br>- A pending state like `_cb_pending`; `callback_offer_time` with `{when}` = "आज शाम छह बजे" if now < 16:30, else "कल सुबह ग्यारह बजे" (inside CALL_WINDOW).<br>- Yes → `callback_confirm` → `callback_close`. A named time → `_take_callback`. No → `ask_callback_time`. | 1-1.5h |
| F11 | **`ack_roof` echo** (`{roof}` from ROOF_WORD) after a roof-type answer when no size came with it. (`ack_owner` dropped: the field holds no relationship word.) | <1h |
| F13 | **Timeline + finance in one turn (Ashwin, Q1).** A new stage `timeline_finance` asks `ask_timeline_finance` once, after the location and before `close_offer`. It's skipped when both were volunteered, in brisk mode, or after a hurry. Parse: timeline only from a time phrase (`explicit_timeline`), finance only from an explicit EMI/loan yes or no; a bare "हाँ" sets neither (flag `timeline_finance_ambiguous`). The next `close_offer` uses `after_timeline_finance`. | <1h |

Locked lines:
- `_LOCKED_IDS` and session.py LOCKED_EXACT (Track B): add `close_whatsapp` and `enquiry_denied_close`; remove `summary_before_slots` and `recording_note`.
- `intro` stays locked with its new meaning (Q2).

**Exact after_*/return pairs in 2.0.0:**

| Line | Variants added |
|---|---|
| pitch_visit | motive_bill, motive_subsidy, motive_house, motive_referral, motive_powercut, after_family (+ brisk) |
| ask_bill | after_pitch, after_meter, after_roof, return |
| ask_meter | after_pitch, after_bill, return |
| ask_roof_combo | after_pitch, after_meter, return (+ brisk) |
| ask_roof_type, ask_roof_area | after_meter, return |
| ask_roof_pipe, ask_noc, ask_house_name, ask_name_match | return |
| ask_property | after_roof, return |
| ask_location | after_property, after_roof, after_noc, return |
| ask_timeline_finance | after_location, return |
| ask_timeline / ask_finance | after_location / after_timeline, return (existing uses only) |
| close_offer | after_timeline_finance, after_finance, return |
| close_offer_day | return |

after_location and after_timeline on close_offer are left out on purpose: `close_offer` normal already carries the expert piece.

## 8. Line ids

- **New:** `pitch_visit`, `enquiry_check`, `enquiry_denied_close`, `rebuttal_hook_later`, `ask_continue_ok`, `callback_offer_time`, `close_whatsapp`, `ack_roof`, `ask_timeline_finance`.
- **Meaning changed (same id):**
  - `intro`: ends with the enquiry hook, no time check.
  - `close_offer` / `close_offer_day`: carry the expert-visit piece and book the "first visit".
  - `close_recap_1/2/3` / `close_recap_day`: the WhatsApp part moves to `close_whatsapp`.
  - `ask_meter`: owner of the government meter, with the subsidy reason. It no longer asks "is there a meter?" separately; "नहीं लगा" is still parsed.
- **Unused from 2.0.0 (kept one version, marked in the YAML):** `ask_open`, `pitch_short`, `ask_permission`, `open_nothing_bridge`, `say_back_bill_saving`, `summary_before_slots`, `recording_note`, `ask_pending_prefix`.
- **Dropped from the draft:** `lead_in`, `pitch_subsidy`, `pitch_expert`, `ack_owner`, the `say_back_motive_*` lines (folded into `pitch_visit` variants).
- **Stale pre-generated wavs (text changed at an existing (id, mood, n)), to delete:** `intro`, `ask_bill`, `ask_bill_over_1500`, `ask_meter`, `ask_roof_combo`, `ask_roof_type`, `ask_roof_type_help`, `ask_roof_area`, `ask_noc`, `ask_name_match`, `ask_location`, `ask_finance`, `ask_other_interest`, `identity_other_ok`, `close_offer`, `close_offer_day`, `close_recap_1/2/3`, `close_recap_day`, `any_questions`, `nq_close` (shortened, same meaning), all nine `rebuttal_*`, and all eleven `faq_*` (42 ids).
- **New and on (Ashwin, Q1):** `ask_timeline_finance`. Timeline is taken only from a time phrase and finance only from an explicit EMI/loan yes or no, because a bare "हाँ" is ambiguous.
- **objections.yaml / questions.yaml:** the 2.0.0 rows are tagged `script: 2` and versioned with the script (Q4).
- **questions.yaml:** the 30 answers that exceeded 18 words are cut to ≤18, with the same facts.

## 9. Demo (12:00 today) vs v2

- **The demo runs on 1.0.0 unchanged.** Nothing in this work touches the live deployment, the shared working tree or the 1.0.0 content.
- **v2 lives on its own branch** (`feature/TECH-46-script-v2`, once the ticket is confirmed), with the YAML at 2.0.0.
- **v2 goes live only when all of these hold:**
  - Ashwin approves.
  - Track A's F-items are in, with tests.
  - The full test suite passes.
  - The coordinator's offline replays of Ashwin's 5 calls pass.
  - The stale wavs listed in §8 are deleted.
- **First play of every new or reworded variant is live TTS** (no pre-generation, by policy), so expect a little extra latency on early v2 calls.
- **With the Postgres script store (Track A, 0096eaa),** 2.0.0 is imported with `python -m voice_agent.script_store import <yaml> --version 2.0.0` (not live); Ashwin makes it live from the console. Imported from this YAML (same structure: lines → text → mood → variants; new mood keys `after_<stage>`, `return`, `motive_<kind>`, `after_family`). Going live is the store's separate step.

## 9a. Tests Track A updates when the 2.0.0 flow lands

Run against the 2.0.0 files, tests/test_content.py and tests/test_questions_bank.py fail only on pinned 1.0.0 behaviour. The style rules (continue variants, a sentence break before the question in close_offer, Devanagari बिल, no digits) all pass. What needs updating:
- the mood allow-list (`after_<stage>`, `return`, `motive_<kind>`, `after_family`)
- pinned 1.0.0 texts (`ask_bill` #1, `ask_roof_combo` #1, `identity_other_ok`, the intro consent sentence, "ताकि" reasons)
- recaps no longer say "confirm करेगी" (moved to `close_whatsapp`)
- `rebuttal_trust` drops "subsidy paperwork" (the KB says "assists")
- `ask_house_name` now has a `return` variant
- the `script` key on bank rows

## 10. Decisions

- **Q1 (Ashwin: yes):** one light `ask_timeline_finance` turn before the close offer (F13).
- **Q2 (Ashwin: yes):** `intro` becomes the enquiry hook; it stays locked with the new meaning.
- **Q3 (Ashwin: yes):** `summary_before_slots` is dropped (F6).
- **Q4 (settled): bank rows are versioned, not retired.** Rebuttal/reassure rows in objections.yaml and all questions.yaml rows carry `script: 2`. Track A tags the old seeds `script: 1` (rebuttal/reassure rows only; matching examples stay untagged). `pick()` and Q&A matching read rows for the live script's major version plus untagged rows, so going live and rolling back switch the banks with the lines.

## Appendix: human-call evidence

- Calls: 347 diarized (21 Hot, 141 Moderate, 181 Cold). Read in full: 13 good and 8 weak.
- Agent words per turn: Hot 11.8, Cold 10.9.
- Order in good calls: bill → meter/roof → area → meter+property name → address → slot. Property type, timeline and finance are rarely asked.
- Reasons appear at ownership/subsidy. The bot says only "for the subsidy paperwork", because the KB doesn't state the ownership rule.
- Caveats: `pitch_sop_score` is a weak signal, and roles are sometimes swapped in the diarization.
