"""Real disposable PostgreSQL and JetStream fixture process supervisor."""
from __future__ import annotations
import os, socket, subprocess, time, json, shutil
from pathlib import Path
import psycopg2
from psycopg2 import sql

def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1",0))
        return s.getsockname()[1]

class Services:
    def __init__(self,root,pgbin,pgshare,natsbin,library_path=None):
        self.root=Path(root).absolute()
        self.pgbin=Path(pgbin).absolute()
        self.pgshare=Path(pgshare).absolute()
        self.natsbin=Path(natsbin).absolute()
        self.env=os.environ.copy()
        if library_path:self.env["LD_LIBRARY_PATH"]=str(Path(library_path).absolute())
        self.pgport,self.natsport=port(),port()
        self.processes=[]
        self.pgurl=f"postgresql://tgse_owner@127.0.0.1:{self.pgport}"
        self.url=f"nats://127.0.0.1:{self.natsport}"
        self.root.mkdir(parents=True,exist_ok=False)

    def postgres(self,db="postgres",role="tgse_owner"):
        return f"postgresql://{role}@127.0.0.1:{self.pgport}/{db}"

    def db_command(self,cmd):
        c=psycopg2.connect(self.postgres());c.autocommit=True
        try:
            with c.cursor() as cur: cur.execute(cmd)
        finally:c.close()

    def start(self):
        pg=self.root/"pg"
        with (self.root/"initdb.log").open("wb") as f:
            subprocess.run([str(self.pgbin/"initdb"),"-D",str(pg),"-L",str(self.pgshare),
                "--username=tgse_owner","--auth-local=trust","--auth-host=trust","--no-locale","-E","UTF8"],
                env=self.env,stdout=f,stderr=subprocess.STDOUT,check=True)
        self.pgprocess=self.launch("postgres",[str(self.pgbin/"postgres"),"-D",str(pg),
                       "-h","127.0.0.1","-p",str(self.pgport),"-c","unix_socket_directories=","-c","max_connections=100"])
        for _ in range(100):
            try:
                c=psycopg2.connect(self.postgres(),connect_timeout=1); c.close();break
            except psycopg2.OperationalError: time.sleep(.1)
        else: raise RuntimeError("postgres did not start")
        self.start_nats()
        self.db_command("CREATE ROLE tgse_runtime LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT")
        self.db_command("CREATE DATABASE tgse_template")
        env=self.env|{"DATABASE_URL":self.postgres("tgse_template"),"NATS_ENABLED":"false","OTEL_ENABLED":"false",
                       "JWT_SECRET_KEY":"disposable-scale04-not-for-deployment"}
        with (self.root/"migration.log").open("wb") as log:
            subprocess.run([os.environ.get("TGSE_PYTHON") or os.sys.executable,"-m","alembic","upgrade","head"],
                           env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
        c=psycopg2.connect(self.postgres("tgse_template"))
        try:
            with c,c.cursor() as cur:
                cur.execute("GRANT USAGE ON SCHEMA public TO tgse_runtime")
                cur.execute("GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO tgse_runtime")
                cur.execute("REVOKE DELETE ON execution_records,execution_delivery_acks FROM tgse_runtime")
                cur.execute("REVOKE UPDATE ON execution_delivery_acks FROM tgse_runtime")
                cur.execute("REVOKE UPDATE, DELETE ON governance_audit_events,event_store FROM tgse_runtime")
                cur.execute("REVOKE INSERT, UPDATE, DELETE ON missions,scheduled_jobs FROM tgse_runtime")

                cur.execute("GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA public TO tgse_runtime")
                cur.execute("SELECT version_num FROM alembic_version")
                revision=cur.fetchone()[0]
                cur.execute("SELECT version()")
                version=cur.fetchone()[0]
        finally:c.close()
        (self.root/"service.json").write_text(json.dumps({"postgres":version,"alembic":revision,"runtime_role":"tgse_runtime",
                        "nats_server":subprocess.check_output([str(self.natsbin),"-v"],text=True).strip()},indent=2))

    def launch(self,name,argv):
        log=(self.root/(name+".log")).open("ab")
        p=subprocess.Popen(argv,env=self.env,stdout=log,stderr=subprocess.STDOUT)
        log.close()
        self.processes.append(p)
        return p

    def start_nats(self):
        self.natsprocess=self.launch("nats",[str(self.natsbin),"-js","-a","127.0.0.1","-p",str(self.natsport),
                                           "-sd",str(self.root/"jetstream")])
        for _ in range(100):
            try:
                with socket.create_connection(("127.0.0.1",self.natsport),timeout=.2):return
            except OSError:time.sleep(.1)
        raise RuntimeError("NATS did not start")

    def stop_nats(self):
        self.natsprocess.terminate()
        self.natsprocess.wait(timeout=10)

    def close(self):
        for p in reversed(self.processes):
            if p.poll() is None:
                p.terminate()
                try:p.wait(timeout=15)
                except subprocess.TimeoutExpired:p.kill();p.wait()

    def create_db(self,name):
        c=psycopg2.connect(self.postgres());c.autocommit=True
        try:
            with c.cursor() as cur:cur.execute(sql.SQL("CREATE DATABASE {} TEMPLATE tgse_template").format(sql.Identifier(name)))
        finally:c.close()

    def dump(self, name, output):
        with Path(output).open("wb") as f:
            subprocess.run([str(self.pgbin/"pg_dump"),"--dbname",self.postgres(name),"--data-only",
                "--table=execution_records","--table=execution_delivery_acks","--table=ile_observation_records","--table=ile_observation_index","--table=ile_observation_withdrawals","--table=governance_assets","--table=governance_lineage_events","--table=governance_audit_events","--table=governance_approvals","--table=governance_policies","--table=event_store","--table=missions","--table=scheduled_jobs","--table=tenants","--table=leads","--table=opportunities","--table=deals"],
                env=self.env,stdout=f,check=True)

    def preserve_logs(self, destination, prune=False):
        destination=Path(destination)
        destination.mkdir(parents=True,exist_ok=True)
        for name in ("initdb.log","migration.log","postgres.log","nats.log","service.json","lock-waits.jsonl"):
            if (self.root/name).exists(): shutil.copy2(self.root/name,destination/name)
        if prune: shutil.rmtree(self.root)
