from dhanhq import DhanContext, dhanhq

dhan_context = DhanContext("1103561165","eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzUxMiJ9.eyJpc3MiOiJkaGFuIiwicGFydG5lcklkIjoiIiwiZXhwIjoxNzgwNDUzNTA0LCJpYXQiOjE3ODAzNjcxMDQsInRva2VuQ29uc3VtZXJUeXBlIjoiU0VMRiIsIndlYmhvb2tVcmwiOiIiLCJkaGFuQ2xpZW50SWQiOiIxMTAzNTYxMTY1In0.ndSlk9lrTppghndlCyNx8h2Za7mwLm1IcK8AIeMaPWsPySN7_PQkTup5mbUS-54uWuURcWD5U9KES4qPHT52cg")
dhan = dhanhq(dhan_context)

o = dhan.option_chain(
    under_security_id=13,                       # Nifty
    under_exchange_segment="IDX_I",
    expiry="2026-06-02"
)
print(o)
