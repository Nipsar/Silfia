"""Search in a subprocess; dependencies isolated from Irene's Python packages."""
import json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent/'search_libs'))
from ddgs import DDGS
if __name__=='__main__':
    query=sys.stdin.read(4000)
    rows=DDGS(timeout=8).text(query,max_results=6,region='wt-wt',safesearch='moderate',backend='duckduckgo,bing')
    print(json.dumps(rows,ensure_ascii=True))
