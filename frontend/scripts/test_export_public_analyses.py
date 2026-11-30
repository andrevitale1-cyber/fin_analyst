import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location('exp', Path(__file__).with_name('export-public-analyses.py'))
exp = importlib.util.module_from_spec(spec); spec.loader.exec_module(exp)

body = '**Period confirmation:** matches.\n\n**Revenue up.**\n\n**Market reaction:**\n\nNo data provided.\n\n**AI Conclusion:** Good.\n\nAI Quarter Score: 4/5'
out = exp.clean_quarterly(body)
assert 'Period confirmation' not in out and 'Market reaction' not in out and 'Score' not in out, out
assert out.startswith('**Revenue up.**') and '**AI Conclusion:** Good.' in out, out
table = body.replace('No data provided.', '| Window | Change |\n|---|---:|\n| 5d | +1% |')
assert '| 5d | +1% |' in exp.clean_quarterly(table)
assert exp.clean_call('**1. Drivers**\ntext\n\n**5. Key moments**\nquote') == '**1. Drivers**\ntext'
print('export cleanup ok')
