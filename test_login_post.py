import requests
s = requests.Session()
r = s.post('http://127.0.0.1:5000/login', data={'username':'t','phone':'999','location':'x'}, allow_redirects=False)
print('status', r.status_code)
print('location', r.headers.get('Location'))
print('cookies', s.cookies.get_dict())
