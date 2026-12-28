# -*- coding: utf-8 -*-
with open('tests/test_gateway_cache.py', 'rb') as f:
    content = f.read()
lines = content.split(b'\n')

# 교체할 바이트
newline_body = b'            f\'"body": {{"partId": "", "data": "{body.encode().hex()}"}}"'
newline_close = b'            f"}}"'
newline_paren = b'        )'

lines[117] = newline_body
lines[118] = newline_close
lines[119] = newline_paren

new_content = b'\n'.join(lines)
with open('tests/test_gateway_cache.py', 'wb') as f:
    f.write(new_content)
print('done')
