"""Read-only production SEO probe; never submits forms or changes server data."""
import concurrent.futures
import json
import re
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
ORIGIN = "https://acpro.kz"
class Head(HTMLParser):
    def __init__(self):
        super().__init__()
        self.canonical = []
        self.robots = []
        self.h1 = 0
        self.alternates = {}
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "link" and a.get("rel") == "canonical": self.canonical.append(a.get("href"))
        if tag == "link" and a.get("rel") == "alternate" and a.get("hreflang"): self.alternates[a["hreflang"]] = a.get("href")
        if tag == "meta" and a.get("name", "").lower() == "robots": self.robots.append(a.get("content", ""))
        if tag == "h1": self.h1 += 1
def get(url):
    try:
        req = urllib.request.Request(url, headers={"User-Agent":"ACPro-Owner-SEO-Validation/1.0"})
        with urllib.request.urlopen(req, timeout=15) as r:
            return {"url":url,"final":r.url,"status":r.status,"content_type":r.headers.get("Content-Type"),"x_robots_tag":r.headers.get("X-Robots-Tag","")}, r.read(2000000).decode("utf-8","replace")
    except urllib.error.HTTPError as e:
        return {"url":url,"final":e.url,"status":e.code}, ""
    except Exception as e:
        return {"url":url,"error":str(e)}, ""
def page(url):
    result, body = get(url)
    h = Head()
    h.feed(body)
    result.update(canonical=h.canonical, h1=h.h1, robots=h.robots, alternates=h.alternates)
    result["ok"] = result.get("status")==200 and result.get("final")==url and h.canonical==[url] and h.h1==1 and not re.search(r"\bnoindex\b", " ".join(h.robots+[result.get("x_robots_tag","")]), re.I)
    return result
robots, text = get(ORIGIN+"/robots.txt")
robots["body_excerpt"] = text[:500]
robots["ok"] = robots.get("status")==200 and robots.get("final")==ORIGIN+"/robots.txt" and "text/plain" in (robots.get("content_type") or "").lower() and bool(re.search(r"(?im)^User-agent:\s*\*",text)) and bool(re.search(r"(?im)^Sitemap:\s*https://acpro\.kz/sitemap\.xml\s*$",text))
sitemap, xml = get(ORIGIN+"/sitemap.xml")
urls = []
try:
    root = ET.fromstring(xml)
    urls = [e.text.strip() for e in root.findall("{http://www.sitemaps.org/schemas/sitemap/0.9}url/{http://www.sitemaps.org/schemas/sitemap/0.9}loc") if e.text]
except ET.ParseError as e:
    sitemap["parse_error"]=str(e)
valid = [u for u in dict.fromkeys(urls) if urlsplit(u).scheme=="https" and urlsplit(u).netloc=="acpro.kz"]
sitemap["url_count"]=len(urls)
sitemap["ok"]=sitemap.get("status")==200 and sitemap.get("final")==ORIGIN+"/sitemap.xml" and "xml" in (sitemap.get("content_type") or "").lower() and bool(urls) and len(urls)==len(valid)
sitemap["invalid_or_duplicate_count"]=len(urls)-len(valid)
with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
    pages=list(pool.map(page,valid[:100]))
redirects=[get(u)[0] for u in ["http://acpro.kz/","https://www.acpro.kz/"]]
for redirect in redirects:
    redirect["ok"]=redirect.get("status")==200 and redirect.get("final")==ORIGIN+"/"
manifest=json.loads(Path("seo-manifest.json").read_text(encoding="utf-8"))
expected=[p["url"] for p in manifest["pages"]]+[ORIGIN+"/privacy.html"]
missing=[url for url in expected if url not in valid]
# When the sitemap cannot be read, probe only representative pages, not the entire catalogue.
sample=[ORIGIN+"/",ORIGIN+"/services.html",ORIGIN+"/prices.html",ORIGIN+"/kk/",ORIGIN+"/en/",ORIGIN+"/ozonirovanie-astana.html",ORIGIN+"/uborka-posle-pozhara-astana.html",ORIGIN+"/chistka-bytovoy-tehniki-astana.html"]
if not valid:
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        pages=list(pool.map(page,sample))

report={"robots":robots,"sitemap":sitemap,"pages":pages,"redirects":redirects,"expected_count":len(expected),"missing_from_sitemap":missing,"limitations":["HTTP checks are not proof of indexing or ranking.","No requests to private panels, no submissions."]}
ready=robots["ok"] and sitemap["ok"] and not missing and bool(pages) and all(p["ok"] for p in pages) and all(r["ok"] for r in redirects)
report["summary"]={"pages_ok":sum(p["ok"] for p in pages),"pages_checked":len(pages),"expected_count":len(expected),"missing_count":len(missing),"status":"PASS" if ready else "BLOCKED_OR_NOT_DEPLOYED"}
Path("production-seo-audit.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
print(json.dumps({k:report[k] for k in ["robots","sitemap","redirects","summary"]},ensure_ascii=False))
if not ready:
    raise SystemExit(1)
