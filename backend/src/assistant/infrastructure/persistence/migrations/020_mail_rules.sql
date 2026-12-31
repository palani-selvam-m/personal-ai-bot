-- Mail can be sent and changed as well, by the same rules.
alter table bot_rules drop constraint bot_rules_connector_check;
alter table bot_rules add constraint bot_rules_connector_check
    check (connector in ('erp', 'teams', 'gmail'));
