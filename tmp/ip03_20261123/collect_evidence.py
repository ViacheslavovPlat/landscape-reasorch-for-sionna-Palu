from pathlib import Path
import hashlib, json, re
from pypdf import PdfReader

root = Path('D:/Drone_Sim_Sionna')
out = root / 'docs/ip_security/PALU-G2-20261123-03'
out.mkdir(parents=True, exist_ok=True)
pdf = root / 'scenarios/output/palu_C3_G2_20261117/license.pdf'
page = PdfReader(pdf).pages[1].extract_text(extraction_mode='layout')
start = page.index('(a)', page.index('Article 6.'))
block = page[start:page.index('(d)', start)]
sha = lambda b: hashlib.sha256(b).hexdigest()
raw = block.encode('utf-8')
assert sha(pdf.read_bytes()) == '9cd37d37ea654bbcaf0a2e059e6a3a5b5f76072824d8dd860ccf274ada8951bd'
# Preserve the extraction exactly; compare the pre-existing digest without adjusting bytes.
with (out/'clauses_6abc_textlayer.txt').open('xb') as f: f.write(raw)
literal = [
'© DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS\nby the European Union and ESA; all rights reserved.',
'"produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH\n2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved”.',
'"The\norganisations in charge of the Copernicus programme by law or by delegation do not incur any liability for any use\nof the Copernicus WorldDEM-30".'
]
hashes = {'pdf': sha(pdf.read_bytes()), 'clauses_6abc_textlayer.txt':sha(raw), 'prior_block_digest_matches':sha(raw)=='38b219b7732b565d5b7b7dda98f58152815c0b74c83988f7ec19fee548a827a0'}
for variant, notices in [('literal',literal),('publication',[x.replace('\n',' ') for x in literal])]:
    for label, content in zip(('6a','6b','6c'),notices):
        name=f'{variant}_{label}.txt'
        data=content.encode('utf-8')
        with (out/name).open('xb') as f: f.write(data)
        hashes[name]=sha(data)
    data='\n\n'.join(notices).encode('utf-8')
    name=f'notices_{variant}.txt'
    with (out/name).open('xb') as f: f.write(data)
    hashes[name]=sha(data)
with (out/'hashes.json').open('x',encoding='utf-8') as f: json.dump(hashes,f,indent=2)
print(json.dumps(hashes,indent=2))
