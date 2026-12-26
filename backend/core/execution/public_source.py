"""Fixed, read-only City of Austin open-data transport.
No arbitrary URLs or query language from callers, no contact or account writes.
The separately configured paper gateway remains the receipt/economic owner.
"""
from datetime import datetime,timezone,timedelta
from copy import deepcopy
from urllib.parse import urlencode
import re,ssl,threading,time,json,hashlib,logging
import httpx
from .paper_gateway import PaperUnavailable,loopback_origin

MODE="austin_issued_permits"
DATASET="3syk-w9eu"
URL="https://data.austintexas.gov/resource/"+DATASET+".json"
FIELDS=("permit_number","permittype","contractor_trade","contractor_company_name","contractor_city","issue_date","work_class")
TRADE={
    "hvac companies":("MP","Mechanical Contractor"," AND upper(description) like '%HVAC%'"),
    "plumbing companies":("PP","Plumbing Contractor",""),
}
CODE={v[0]:k for k,v in TRADE.items()}
logger=logging.getLogger(__name__)

class AustinPermits:
    """Company assertions from issued permits, not a license or quality claim."""
    mode=MODE
    max_response=250_000
    # Independent readback is always separate from discovery. Repeated proof
    # traversals may reuse a recent readback, not the discovery response.
    readback_ttl=90
    def __init__(self,proxy=""):
        self.client=httpx.Client(timeout=httpx.Timeout(20,connect=8),
            trust_env=False,follow_redirects=False,verify=ssl.create_default_context(),
            proxy=loopback_origin(proxy) if proxy else None)
        self._cache={};self._lock=threading.Lock();self._status={"status":"not_checked"};self._stats={"discovery_requests":0,"readback_requests":0,"cache_hits":0,"failed_requests":0}

    @staticmethod
    def supports(criteria):
        return (isinstance(criteria,dict) and criteria.get("category") in TRADE
            and criteria.get("city")=="Austin" and criteria.get("capability")=="researcher"
            and type(criteria.get("quantity")) is int and 1<=criteria["quantity"]<=10)

    @staticmethod
    def _predicate(category):
        code,trade,extra=TRADE[category]
        return f"permittype='{code}' AND contractor_trade='{trade}' AND upper(contractor_city)='AUSTIN' AND contractor_company_name IS NOT NULL"+extra

    def _get(self,where,limit,*,order=False):
        params={"$select":",".join(FIELDS),"$where":where,"$limit":limit}
        if order:params["$order"]="issue_date DESC,permit_number ASC"
        with self._lock:self._stats["discovery_requests" if order else "readback_requests"]+=1
        try:
            with self.client.stream("GET",URL,params=params,headers={"Accept":"application/json"}) as r:
                r.raise_for_status()
                if "application/json" not in r.headers.get("content-type","").casefold():raise ValueError
                data=bytearray()
                for chunk in r.iter_bytes():
                    data.extend(chunk)
                    if len(data)>self.max_response:raise ValueError
            rows=json.loads(data)
            if not isinstance(rows,list) or len(rows)>limit or any(not isinstance(x,dict) or set(x)-set(FIELDS) for x in rows):
                raise ValueError
            status={"status":"observed","at":datetime.now(timezone.utc).isoformat(),
                    "rows":len(rows),"response_sha256":hashlib.sha256(data).hexdigest(),
                    "query_sha256":hashlib.sha256(json.dumps(params,sort_keys=True).encode()).hexdigest()}
            with self._lock:self._status=status
            logger.info("Public source read: %s",json.dumps(status,sort_keys=True))
            return rows
        except (httpx.HTTPError,ValueError,TypeError):
            with self._lock:
                self._status={"status":"unavailable","at":datetime.now(timezone.utc).isoformat()}
                self._stats["failed_requests"]+=1
            logger.warning("Public source read unavailable")
            raise PaperUnavailable("Austin public permit source unavailable or malformed") from None

    @staticmethod
    def _project(row,category):
        number=row.get("permit_number","")
        code,trade,_=TRADE[category]
        name=row.get("contractor_company_name")
        day=row.get("issue_date")
        city=row.get("contractor_city")
        work=row.get("work_class","")
        if (not isinstance(number,str) or not re.fullmatch(r"\d{4}-\d{6} "+code,number)
            or row.get("permittype")!=code or row.get("contractor_trade")!=trade
            or not isinstance(city,str) or city.upper()!="AUSTIN"
            or not isinstance(name,str) or not 1<=len(name.strip())<=120 or not name.isprintable()
            or not isinstance(day,str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT00:00:00(?:\.\d{3})?",day)
            or not isinstance(work,str) or len(work)>120 or (work and not work.isprintable())):
            return None
        try:issued=datetime.fromisoformat(day).date()
        except ValueError:return None
        if issued>datetime.now(timezone.utc).date():return None
        evidence=URL+"?"+urlencode({"permit_number":number})
        # The fixed query predicate is independently replayed on readback;
        # do not request the unstructured permit description itself.
        return {"id":"austin-permit:"+number,"name":name.strip(),"category":category,
                "city":"Austin","evidence":evidence,"source_assertion":{
                   "provider":"City of Austin","dataset":DATASET,"permit_number":number,"permit_type":code,
                   "contractor_trade":trade,"contractor_city":city,"issue_date":issued.isoformat(),
                   "work_class":work,"basis":"issued mechanical permit mentioning HVAC" if code=="MP" else "issued plumbing permit",
                   "assertion":"provider-listed contractor company and locality; not license, quality, or contact verification"}}

    def discover(self,tenant,criteria,limit=10):
        if not self.supports(criteria) or type(limit) is not int or not 1<=limit<=10:
            raise PaperUnavailable("Scope outside authorized Austin permit provider")
        category=criteria["category"];now=datetime.now(timezone.utc).date()
        where=self._predicate(category)+f" AND issue_date >= '{(now-timedelta(days=90)).isoformat()}T00:00:00' AND issue_date <= '{now.isoformat()}T23:59:59'"
        raw=self._get(where,100,order=True)
        observed_at=datetime.now(timezone.utc).isoformat()
        seen=set();ids={};selected=[]
        for x in raw:
            row=self._project(x,category)
            if row is None or row["source_assertion"]["issue_date"]<(now-timedelta(days=90)).isoformat():continue
            rid=row["id"]
            if rid in ids and ids[rid]!=row:raise PaperUnavailable("Conflicting public permit identity")
            ids[rid]=row
            key=" ".join(row["name"].casefold().split())
            if key in seen:continue
            seen.add(key);selected.append(row)
        selected=selected[:limit]
        for row in selected:row["source_observed_at"]=observed_at
        # Do not let an earlier readback serve as the independent check for a
        # fresh discovery; discard any cache entry for just the newly read IDs.
        with self._lock:
            for row in selected:self._cache.pop((tenant,row["id"]),None)
        return selected

    def record(self,tenant,rid):
        if not isinstance(rid,str) or not re.fullmatch(r"austin-permit:\d{4}-\d{6} (MP|PP)",rid):return None
        number=rid.removeprefix("austin-permit:");category=CODE[number[-2:]]
        key=(tenant,rid)
        with self._lock:
            found=self._cache.get(key)
            if found and found[0]>time.monotonic():
                self._stats["cache_hits"]+=1
                return deepcopy(found[1])
        rows=self._get(self._predicate(category)+f" AND permit_number='{number}'",2)
        if not rows:return None
        if len(rows)!=1:raise PaperUnavailable("Public permit identity not unique")
        result=self._project(rows[0],category)
        if not result or result["id"]!=rid:raise PaperUnavailable("Public permit readback mismatch")
        with self._lock:
            now=time.monotonic()
            if len(self._cache)>=256:self._cache={k:v for k,v in self._cache.items() if v[0]>now}
            if len(self._cache)<256:self._cache[key]=(now+self.readback_ttl,deepcopy(result))
        return result

    def status(self):
        with self._lock:return {**self._status,**self._stats}
    def close(self):self.client.close()
