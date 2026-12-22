"""Optional APIM classification. Domain tools independently validate facts and write intent."""
import json
import os
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def classify(message):
    endpoint = os.getenv('APIM_CHAT_URL')
    if not endpoint:
        return 'unknown'
    if not endpoint.startswith('https://'):
        raise ValueError('APIM_CHAT_URL requires TLS')
    token_query = urlencode({'resource':os.environ['APIM_RESOURCE'],'api-version':'2019-08-01'})
    identity = Request(os.environ['IDENTITY_ENDPOINT']+'?'+token_query,
                       headers={'X-IDENTITY-HEADER':os.environ['IDENTITY_HEADER']})
    with urlopen(identity,timeout=2) as response:
        token = json.load(response)['access_token']
    prompt = ('Classify this Korean housing inquiry. Reply exactly reservation for questions about '
              'documents needed for a housing consultation, price for apartment sale prices, '
              'report for regional sale price comparisons, or unknown. Never infer a transaction or eligibility.')
    body = {'model':os.environ['APIM_MODEL'],'messages':[{'role':'system','content':prompt},
            {'role':'user','content':message}],'temperature':0,'max_tokens':8}
    req = Request(endpoint,data=json.dumps(body).encode(),headers={'Authorization':'Bearer '+token,
                  'Content-Type':'application/json'})
    with urlopen(req,timeout=8) as response:
        label = json.load(response)['choices'][0]['message']['content'].strip()
    return label if label in ('reservation','price','report') else 'unknown'
