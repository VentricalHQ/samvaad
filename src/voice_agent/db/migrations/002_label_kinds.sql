-- Every customer turn gets a label: besides objection / intent / question, an "answer" (label = the slot it answers, or
-- 'unspecified') or "other" (label = 'other'). Intent ids also include 'language'.
ALTER TABLE turn_labels DROP CONSTRAINT turn_labels_label_kind_check;
ALTER TABLE turn_labels ADD CONSTRAINT turn_labels_label_kind_check
    CHECK (label_kind IN ('objection', 'intent', 'question', 'answer', 'other'));
