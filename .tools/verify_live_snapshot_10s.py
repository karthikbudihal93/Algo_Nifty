import time, requests, json
url='http://127.0.0.1:5000/api/state'
for i in range(6):
    try:
        r=requests.get(url, timeout=10)
        data=r.json()
        s=data.get('market_snapshot')
        ts=data.get('last_live_price_update')
        print(f'[{i}] last_live_price_update={ts}')
        if s:
            print(' snapshot.ts=', s.get('timestamp'))
            print('  nifty=', s.get('nifty_price'))
            print('  atm=', s.get('atm_strike'))
            prices=s.get('prices') or {}
            print('  prices sample count=', len(prices))
            for k,v in list(prices.items())[:6]:
                print('   ', k, v)
        else:
            print(' snapshot: None')
    except Exception as e:
        print('error', e)
    time.sleep(11)
