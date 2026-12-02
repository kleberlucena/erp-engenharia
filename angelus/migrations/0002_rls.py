from django.db import migrations

TABLES = ("product", "extra", "deliveryzone", "order")

def enable(apps, editor):
    if editor.connection.vendor != "postgresql":
        return
    for model in TABLES:
        table = editor.quote_name("angelus_" + model)
        editor.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        editor.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        editor.execute(f"""
            CREATE POLICY tenant_isolation ON {table}
            USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
            WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
        """)

def disable(apps, editor):
    if editor.connection.vendor != "postgresql":
        return
    for model in TABLES:
        table = editor.quote_name("angelus_" + model)
        editor.execute(f"DROP POLICY tenant_isolation ON {table}")
        editor.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
        editor.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")

class Migration(migrations.Migration):
    dependencies = [("angelus", "0001_initial")]
    operations = [migrations.RunPython(enable, disable)]
