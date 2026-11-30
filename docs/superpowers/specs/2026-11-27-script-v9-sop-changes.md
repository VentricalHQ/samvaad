# Script 9.0.0 (SOP order): every changed or new line, for Ashwin's review

Base: content/v8 (8.0.0). Rohit copy: content/v9_rohit (9.1.0), same lines with the first person masculine.

**Flow order:** `[pitch, timeline, bill, meter, name_match, property, noc, roof_type, roof_pipe, roof_area, slot, location]` → `[pitch, bill, meter_present, meter, name_match, roof_type, roof_pipe, roof_area, property, noc, timeline, slot, location]`

| line | mood[i] | before (8.0.0) | after (9.0.0) |
|---|---|---|---|
| ask_meter | after_bill[0] | ठीक है। घर और meter किसके नाम पर हैं? | ठीक है। Meter किसके नाम पर है? |
| ask_meter | brisk[0] | घर और meter किसके नाम पर? | Meter किसके नाम पर? |
| ask_meter | continue[0] | और ये घर और meter किसके नाम पर हैं? | और ये meter किसके नाम पर है? |
| ask_meter | empathetic[0] | बस एक बात, घर और meter किसके नाम पर हैं? | बस एक बात, meter किसके नाम पर है? |
| ask_meter | normal[0] | घर और बिजली का meter किसके नाम पर हैं? | ये बिजली का meter किसके नाम पर है? |
| ask_meter | normal[1] | Meter और घर आपके नाम पर हैं, या परिवार में किसी के? | Meter आपके नाम पर है, या परिवार में किसी के? |
| ask_meter | normal[2] | घर और meter, दोनों किसके नाम पर हैं? | और ये meter किसके नाम पर लगा है? |
| ask_meter | repeat[0] | घर और meter किसके नाम पर हैं? | Meter किसके नाम पर है? |
| ask_meter | return[0] | तो घर और meter किसके नाम पर हैं? | तो meter किसके नाम पर है? |
| ask_meter_present | after_bill[0] | — (new) | अच्छा। घर पर सरकारी बिजली का पक्का meter लगा है? |
| ask_meter_present | brisk[0] | — (new) | सरकारी पक्का meter लगा है? |
| ask_meter_present | continue[0] | — (new) | और घर पर सरकारी बिजली का पक्का meter लगा है? |
| ask_meter_present | normal[0] | — (new) | क्या घर पर सरकारी बिजली का पक्का meter लगा है? |
| ask_meter_present | normal[1] | — (new) | आपके घर में बिजली विभाग का permanent meter लगा हुआ है? |
| ask_meter_present | normal[2] | — (new) | घर में सरकारी बिजली का meter लगा है, या अभी temporary है? |
| ask_meter_present | repeat[0] | — (new) | मैं पूछ रही थी, घर पर सरकारी बिजली का पक्का meter लगा है? |
| ask_meter_present | return[0] | — (new) | तो घर पर सरकारी पक्का meter लगा है? |
| ask_noc | brisk[0] | Society से NOC मिल जाएगा? | Society से छत की permission मिल जाएगी? |
| ask_noc | continue[0] | और छत आपकी अपनी है, या society से NOC? | और छत की permission society से मिल जाएगी? |
| ask_noc | normal[0] | Apartment में permission लगती है। Society से NOC मिल जाएगा? | Flat में छत society की होती है। वहाँ panel की permission मिल जाएगी? |
| ask_noc | normal[2] | क्या society से NOC मिल पाएगा, अगर छत आपकी नहीं है? | छत पर panel लगाने की permission society से मिल जाएगी? |
| ask_noc | return[0] | तो society से NOC मिल पाएगा? | तो society से छत की permission मिल जाएगी? |
| ask_owner_permission | brisk[0] | मालिक की permission या NOC है? | मालिक की permission है? |
| ask_owner_permission | continue[0] | और मकान मालिक से permission या NOC है? | और मकान मालिक से permission है? |
| ask_owner_permission | normal[0] | मकान मालिक से छत पर solar के लिए permission या NOC है? | मकान मालिक से छत पर solar के लिए permission है? |
| ask_property | normal[2] | Property कैसी है, independent घर, apartment या commercial? | आपका अपना अलग घर है, या आप flat में रहते हैं? |
| ask_roof_area | normal[1] | छत का size मोटा-मोटा, जैसे बीस बाय तीस feet? | छत की लंबाई-चौड़ाई कितने feet होगी, अंदाज़ा बताइए? |
| ask_roof_area_help | continue[0] | — (new) | और मोटा-मोटा, छत अट्ठाईस गज से बड़ी होगी? |
| ask_roof_area_help | normal[0] | — (new) | कोई बात नहीं। मोटा-मोटा, छत अट्ठाईस गज से बड़ी होगी? |
| ask_roof_area_help | normal[1] | — (new) | अंदाज़ा ही काफ़ी है। छत ढाई सौ square feet से बड़ी है? |
| ask_roof_combo | normal[1] | छत लेंटर वाली है या टीन की, कितने गज की? | आपकी छत लेंटर वाली पक्की है, या टीन की? |
| ask_roof_type | after_meter[0] | अब छत, पक्की लेंटर वाली है या टीन की? | अब छत, लेंटर-ढलाई की है, ईंट-गाटर की, या टीन की? |
| ask_roof_type | brisk[0] | छत पक्की है या टीन की? | छत लेंटर-ढलाई, ईंट-गाटर, या टीन की? |
| ask_roof_type | continue[0] | और छत कैसी है, पक्की लेंटर वाली या टीन की? | और छत लेंटर-ढलाई की है, ईंट-गाटर की, या टीन की? |
| ask_roof_type | empathetic[0] | बस ये जानना था, छत पक्की है या टीन की? | बस ये जानना था, छत लेंटर-ढलाई की है, ईंट-गाटर की, या टीन की? |
| ask_roof_type | normal[0] | Panels छत पर लगेंगे। छत पक्की है या टीन की? | Panels छत पर लगेंगे। छत लेंटर-ढलाई की है, ईंट-गाटर की, या टीन की? |
| ask_roof_type | normal[1] | और छत कैसी है, पक्की ढलाई वाली या टीन की? | और छत कैसी है, लेंटर-ढलाई, ईंट-गाटर, या टीन की? |
| ask_roof_type | normal[2] | आपकी छत पक्की है न, लेंटर वाली, या टीन की? | आपकी छत लेंटर-ढलाई वाली है, ईंट-गाटर वाली, या टीन की? |
| ask_roof_type | return[0] | तो छत पक्की है या टीन की? | तो छत लेंटर-ढलाई की है, ईंट-गाटर की, या टीन की? |
| ask_roof_type_help | continue[0] | और आसान भाषा में, छत सीमेंट की है या टीन की? | और छत सीमेंट की ढलाई है, ईंट-गाटर की, या टीन की चादर? |
| ask_roof_type_help | normal[0] | ऊपर सीमेंट की ढलाई है, या टीन की चादर? | मतलब ऊपर सीमेंट-सरिया की ढलाई है, ईंटों पर गाटर-पट्टी है, या टीन की चादर? |
| ask_roof_type_help | normal[1] | छत सीमेंट वाली पक्की है, या टीन की चादर? | आसान भाषा में, छत सीमेंट की ढलाई है, ईंट-पट्टी की, या टीन की? |
| close_offer | after_finance[0] | वो expert visit पर बताएँगे। Visit कल सुबह, दोपहर या शाम? | वो expert visit पर बताएँगे। कल सुबह साढ़े नौ, दोपहर साढ़े बारह, या शाम चार? |
| close_offer | after_roof[0] | ठीक है, तो visit रख लेते हैं। कल सुबह, दोपहर या शाम? | ठीक है। कल सुबह साढ़े नौ, दोपहर साढ़े बारह, या शाम चार बजे? |
| close_offer | brisk[0] | Visit कल रख दूँ। सुबह, दोपहर या शाम? | कल सुबह साढ़े नौ, दोपहर साढ़े बारह, या शाम चार बजे? |
| close_offer | continue[0] | तो visit रख लेते हैं। कल सुबह, दोपहर या शाम? | तो कल सुबह साढ़े नौ, दोपहर साढ़े बारह, या शाम चार बजे? |
| close_offer | normal[0] | बढ़िया, तो visit रख देती हूँ। कल सुबह, दोपहर या शाम? | बढ़िया। कल सुबह साढ़े नौ, दोपहर साढ़े बारह, या शाम चार बजे, कौन सा ठीक है? |
| close_offer | normal[1] | तो visit रख लेते हैं। कल सुबह, दोपहर या शाम? | Visit कल रखते हैं। सुबह साढ़े नौ, दोपहर साढ़े बारह, या शाम चार बजे? |
| close_offer | return[0] | तो visit कल सुबह, दोपहर या शाम? | तो visit कल, सुबह साढ़े नौ, दोपहर साढ़े बारह, या शाम चार? |
| close_offer_day | brisk[0] | {day} visit रख दूँ। सुबह, दोपहर या शाम? | {day} सुबह साढ़े नौ, दोपहर साढ़े बारह, या शाम चार बजे? |
| close_offer_day | continue[0] | तो {day} visit रख देती हूँ। सुबह, दोपहर या शाम? | तो {day} सुबह साढ़े नौ, दोपहर साढ़े बारह, या शाम चार बजे? |
| close_offer_day | normal[0] | Visit में ही quotation मिलेगा। {day} सुबह, दोपहर या शाम? | Visit में ही quotation मिलेगा। {day} सुबह साढ़े नौ, दोपहर साढ़े बारह, या शाम चार? |
| close_offer_day | normal[1] | चलिए, {day} visit रखते हैं। सुबह, दोपहर या शाम? | {day} सुबह साढ़े नौ, दोपहर साढ़े बारह, या शाम चार बजे, कौन सा ठीक है? |
| close_offer_day | return[0] | तो {day} की visit, सुबह, दोपहर या शाम? | तो {day} की visit, सुबह साढ़े नौ, दोपहर साढ़े बारह, या शाम चार? |
| close_whatsapp | brisk[0] | Team WhatsApp पर confirm करेगी, location वहीं भेज दीजिए। कुछ पूछना है? | Team WhatsApp पर confirm करेगी। Visit पर छत का access दिलवा दीजिएगा। |
| close_whatsapp | normal[0] | Team WhatsApp पर confirm करेगी, location वहीं भेज दीजिएगा। कुछ पूछना है? | Team WhatsApp पर confirm करेगी, location वहीं भेजिए। Visit पर छत का access दिलवा दीजिएगा। |
| close_whatsapp | normal[1] | हमारी team WhatsApp पर confirm करेगी, वहीं location भेज दीजिए। कोई सवाल? | Team WhatsApp पर location माँगेगी। Visit के दिन छत तक जाने का रास्ता खुला रखिएगा। |
| confirm_meter_pending | normal[0] | मतलब अभी permanent सरकारी meter नहीं लगा है। उसके लिए apply करना बाकी है, सही? | मतलब अभी permanent सरकारी meter नहीं लगा है, सही? |
| confirm_meter_pending | normal[1] | तो अभी permanent meter लगा नहीं है। अभी उसकी application बाकी है, ठीक समझा मैंने? | तो अभी पक्का सरकारी meter नहीं लगा है, ठीक समझा मैंने? |
| confirm_no_noc | normal[0] | मतलब छत आपके नाम पर नहीं है। और society से NOC भी नहीं मिल पाएगा, सही? | तो society से छत की permission नहीं मिलेगी, मैं सही समझी? |
| confirm_no_noc | normal[1] | तो छत का ownership भी नहीं है और NOC भी नहीं मिलेगा। ठीक समझा मैंने? | मतलब society से छत पर panel की permission नहीं मिल पाएगी, सही? |
| confirm_roof_brick | normal[0] | मतलब छत ईंट वाली है, लेंटर या ढलाई वाली नहीं? | मतलब छत ईंट-गाटर वाली है, लेंटर-ढलाई वाली नहीं, सही? |
| confirm_roof_brick | normal[1] | तो छत ईंट की बनी है, पक्की लेंटर वाली नहीं, सही? | तो छत ईंटों पर गाटर-पट्टी वाली है, सीमेंट की ढलाई नहीं, सही? |
| offer_slots_day | brisk[0] | {day} सुबह, दोपहर या शाम, कौन सा slot ठीक है? | {day} सुबह साढ़े नौ, दोपहर साढ़े बारह, या शाम चार बजे? |
| offer_slots_day | continue[0] | और {day} सुबह, दोपहर या शाम, कौन सा time ठीक रहेगा? | और {day} सुबह साढ़े नौ, दोपहर साढ़े बारह, या शाम चार बजे? |
| offer_slots_day | normal[0] | {day} सुबह, दोपहर या शाम, कौन सा time ठीक रहेगा? | {day} सुबह साढ़े नौ, दोपहर साढ़े बारह, या शाम चार बजे, कौन सा ठीक है? |
| offer_slots_day | normal[1] | {day} के तीन slots हैं: सुबह साढ़े नौ से, दोपहर साढ़े बारह से, या शाम चार से. कौन सा ठीक रहेगा? | {day} के तीन slots हैं: सुबह साढ़े नौ, दोपहर साढ़े बारह, या शाम चार। कौन सा ठीक है? |
| pitch_visit_2 | brisk[0] | Quotation उसी visit में, और कोई charge नहीं। ठीक है? | Quotation उसी visit में, कोई charge नहीं। Visit रख दूँ? |
| pitch_visit_2 | normal[0] | Subsidy, warranty सब समझाएँगे और quotation भी देंगे। इसका कोई charge नहीं है, ठीक रहेगा? | Subsidy और warranty भी समझाएँगे। उसी visit में quotation भी मिलेगा, कोई charge नहीं। Visit रख दूँ? |
| pitch_visit_2 | normal[1] | Subsidy और warranty भी बताएँगे, quotation भी उसी visit में। कोई charge नहीं, ठीक है? | उसी visit में quotation भी मिलेगा, कोई charge नहीं। Visit रख दूँ? |
| price_factors | normal[0] | अभी exact price मुश्किल है। Cost phase connection, kW और छत पर कितने panels लगेंगे, इन पर है। | अभी exact price मुश्किल है। Price आपके बिजली connection, system के size और छत की जगह पर तय होता है। |
| price_factors | normal[1] | अभी exact price बताना मुश्किल है। ये phase connection, kW और छत की जगह पर depend है। | अभी exact price बताना मुश्किल है। ये बिजली connection, system के size और छत की जगह पर है। |

## SOP pass 2 (TECH-77): gate-by-gate check against the SOP and Ashwin's decisions

Both files get the top-level `family: sop` (metadata). Same edits in content/v9 and content/v9_rohit (none of the lines below uses a gendered first person).

| line | before | after |
|---|---|---|
| ask_roof_combo (all 9 variants) | asked roof type and size in one line, "पक्की या टीन" (read as RCC, so ईंट-गाटर slipped through) | type only: "छत लेंटर-ढलाई की है, ईंट-गाटर की, या टीन की?" and the same in each mood; the size is asked by ask_roof_area |
| answer_roof_pakka | "हाँ, ज़्यादातर पक्की ही होती है, visit पर confirm हो जाएगा।" (promised the roof is RCC) | "छत की जाँच visit पर team करेगी।" / "ये visit पर team देख लेगी।" |
| ask_meter_present empathetic[0] | none (the re-ask fell back to the same wording) | "कोई बात नहीं। घर पर बिजली विभाग वाला meter लगा है, हाँ या नहीं?" |
| nq_reason_bill (new) | none | "अभी हम इतने कम बिल वाले घरों के लिए system नहीं लगा पाते।" |
| nq_reason_meter (new) | none | "बिना सरकारी पक्के meter के हम panels नहीं लगा पाते।" |
| nq_reason_noc (new) | none | "बिना permission के छत पर panels नहीं लग सकते।" |
| meter_pending_close (new, Future Follow Up) | callback_close (generic) | "ठीक है। सरकारी meter लग जाए, तब हमारी team आपसे फिर बात करेगी। धन्यवाद!" and "कोई बात नहीं। Meter लगने के बाद हमारी team आपको call करेगी। आपका बहुत धन्यवाद!" |

Gate coverage (ask, simpler re-ask, confirm of the disqualifying answer, close): bill (ask_bill, ask_bill_over_1500, confirm_bill_low, nq_reason_bill + nq_close); govt meter (ask_meter_present, its empathetic variant, confirm_no_meter, nq_reason_meter + nq_close; temporary/applied: confirm_meter_pending, meter_pending_close); roof type (ask_roof_type, ask_roof_type_help, confirm_roof_brick, nq_reason_roof_type + nq_close); tin pipe (ask_roof_pipe, empathetic variant, confirm_roof_round_pipe, nq_reason_round_pipe + nq_close); area (ask_roof_area, ask_roof_area_help, confirm_area_small, nq_reason_area + nq_close); ownership/NOC (ask_property, ask_noc, empathetic variants, confirm_no_noc, nq_reason_noc + nq_close; a tenant: ask_owner_permission, ask_can_get_permission, confirm_no_permission); timeline and slot unchanged.

Needs Track A's flow code (content alone cannot do these): add nq_reason_bill/meter/noc to NQ_REASON; use meter_pending_close for Future Follow Up; call ask_roof_area_help as the re-ask for roof_area; stop the combo path (or leave it, it is now type only); answer_roof_pakka must not set roof_type to rcc; flow.order still has name_match, which the decisions do not list (informational in the SOP).
