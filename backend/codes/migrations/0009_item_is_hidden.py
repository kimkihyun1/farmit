# item.is_hidden을 더하고, 이미 들어 있는 '기타' 품목을 숨김으로 바꾼다.
# 이름이 '기타'인 품목은 분류마다 하나씩 있어(기타·두류, 기타·과실류 …) 품목 목록에서 무엇인지 알 수 없다.
# 새로 들어오는 품목은 items.json과 실시간 경매 수집기(collectors/auction)가 값을 정한다
from django.db import migrations, models


def hide_etc(apps, schema_editor):
    apps.get_model('codes', 'Item').objects.filter(name='기타').update(is_hidden=True)


class Migration(migrations.Migration):

    dependencies = [
        ('codes', '0008_load_weather_station'),
    ]

    operations = [
        migrations.AddField(
            model_name='item',
            name='is_hidden',
            field=models.BooleanField(db_default=False, default=False),
        ),
        migrations.RunPython(hide_etc, migrations.RunPython.noop),
    ]
