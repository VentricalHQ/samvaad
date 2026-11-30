-- Agent turns get labels too: label_kind 'agent_act' (label = the act, e.g. greet, pitch_visit, ask_bill, rebuttal:price).
-- worked: did the customer move on positively in the next turns (set afterwards, from the customer labels; NULL = cannot tell).
ALTER TABLE turn_labels DROP CONSTRAINT turn_labels_label_kind_check;
ALTER TABLE turn_labels ADD CONSTRAINT turn_labels_label_kind_check
    CHECK (label_kind IN ('objection', 'intent', 'question', 'answer', 'other', 'agent_act'));
ALTER TABLE turn_labels ADD COLUMN worked boolean;
