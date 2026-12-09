from django.db import migrations

CREATE_TRIGGER = """
CREATE FUNCTION report_events_block_changes() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'report_events is append-only: % is not allowed', TG_OP;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER report_events_no_update_delete
    BEFORE UPDATE OR DELETE ON report_events
    FOR EACH ROW EXECUTE FUNCTION report_events_block_changes();

CREATE TRIGGER report_events_no_truncate
    BEFORE TRUNCATE ON report_events
    FOR EACH STATEMENT EXECUTE FUNCTION report_events_block_changes();
"""

DROP_TRIGGER = """
DROP TRIGGER report_events_no_truncate ON report_events;
DROP TRIGGER report_events_no_update_delete ON report_events;
DROP FUNCTION report_events_block_changes();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("reports", "0001_initial"),
    ]

    operations = [
        migrations.RunSQL(CREATE_TRIGGER, reverse_sql=DROP_TRIGGER),
    ]
