import os
os.environ['DJANGO_SETTINGS_MODULE'] = 'PMS.settings'
import django
django.setup()
from django.template import engines
engine = engines['django']
template = engine.from_string("""
{% for group in grouped_records %}
{% for proc in group.processes %}
<tr>
<td>{{ forloop.parentloop.counter }}</td>
<td rowspan="{{ group.processes|length }}">{{ group.charge_no }}</td>
<td>{{ proc.process_name }}</td>
<td>
<ul>
{% for b in proc.batch_no %}
<li>{{ b }}</li>
{% endfor %}
</ul>
</td>
</tr>
{% endfor %}
{% endfor %}
""")
ctx = {
    'grouped_records': [{
        'charge_no': '4J26-13',
        'processes': [{
            'process_name': 'Heat Treatment Process',
            'batch_no': ['LGB202610051975'],
        }]
    }]
}
print(template.render(ctx))
