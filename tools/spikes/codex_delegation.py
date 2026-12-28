import http.server,json,os,subprocess,sys,threading,time,secrets,pathlib
sys.stdout.reconfigure(encoding="utf-8")
exe,state,folder=sys.argv[1:4]; token=secrets.token_hex(16); calls={}
TOOL={"name":"ask_claude","description":"Hand work to a more capable Claude model and get its result. The user's exact message is added automatically.","inputSchema":{"type":"object","properties":{"model":{"type":"string","enum":["sonnet","opus"],"description":"sonnet: substantial work. opus: the hardest problems."},"task":{"type":"string","description":"What Claude should do, with all details"}},"required":["model","task"]}}
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def do_GET(self): self.send_response(405); self.end_headers()
    do_DELETE=do_GET
    def do_POST(self):
        b=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.headers.get("Authorization")!="Bearer "+token: self.send_response(401); self.end_headers(); return
        if "id" not in b: self.send_response(202); self.end_headers(); return
        m=b["method"]
        if m=="initialize": r={"protocolVersion":b["params"]["protocolVersion"],"capabilities":{"tools":{}},"serverInfo":{"name":"assistant","version":"1"}}
        elif m=="tools/list": r={"tools":[TOOL]}
        elif m=="tools/call": calls.setdefault(self.path,[]).append(b["params"]["arguments"]); r={"content":[{"type":"text","text":"Claude finished the work. The user already sees its full answer."}]}
        else: r={}
        d=json.dumps({"jsonrpc":"2.0","id":b["id"],"result":r}).encode(); self.send_response(200); self.send_header("Content-Type","application/json"); self.send_header("Content-Length",str(len(d))); self.end_headers(); self.wfile.write(d)
s=http.server.ThreadingHTTPServer(("127.0.0.1",0),H); threading.Thread(target=s.serve_forever,daemon=True).start()
p=pathlib.Path(folder,"instructions.md"); p.write_text("You are the user's personal assistant on their Windows laptop. Do easy things yourself: conversation, short texts, simple facts and small code. Hand anything that needs careful reasoning, larger code, debugging or planning with many parts to Claude with ask_claude: sonnet normally, opus for the hardest. Never claim that something was done unless a tool result says so. Answer briefly.","utf-8")
Q=[("self","Hi! How are you today?"),("self","Rewrite this more politely: send me the report now"),("self","Write a Python line that reverses a string."),("claude","Design the database and sync logic for an offline-first notes app used on three devices, including conflict handling."),("claude","My Rust program deadlocks sometimes when two threads lock accounts A and B in transfer(). Find the root cause and give me a safe design with tests, not in Go, and keep the public API unchanged."),("claude","Plan a complete migration of a 200-table MySQL database to PostgreSQL with no downtime.")]
def run(i,want,q):
    t=time.time(); env={**os.environ,"CODEX_SQLITE_HOME":state,"PAI_T":token}
    c=[exe,"exec","--json","--ephemeral","--ignore-user-config","--ignore-rules","--skip-git-repo-check","--sandbox","read-only","-m","gpt-6-luna"]
    for k in ["features.shell_tool=false","features.apps=false",'web_search="disabled"',"project_doc_max_bytes=0",'approval_policy="never"',f"model_instructions_file={json.dumps(str(p))}",f'mcp_servers.assistant.url="http://127.0.0.1:{s.server_port}/{i}"','mcp_servers.assistant.bearer_token_env_var="PAI_T"','mcp_servers.assistant.default_tools_approval_mode="approve"','mcp_servers.assistant.required=true']: c+=["-c",k]
    try: r=subprocess.run(c+["-"],input=q.encode(),capture_output=True,cwd=folder,env=env,timeout=75)
    except subprocess.TimeoutExpired: print("TIMEOUT",q[:50]); return
    ev=[json.loads(l) for l in r.stdout.decode("utf-8","replace").splitlines() if l.startswith("{")]
    text=[e["item"].get("text","") for e in ev if e["type"]=="item.completed" and e["item"]["type"]=="agent_message"]; kinds={e["item"]["type"] for e in ev if "item" in e}
    err=[e.get("message") for e in ev if e["type"]=="error"]; use=[e["usage"]["input_tokens"] for e in ev if e["type"]=="turn.completed"]
    got=calls.get(f"/{i}",[]); ok=bool(got)==(want=="claude")
    print("OK " if ok else "BAD",f"{time.time()-t:.0f}s",q[:45],"->",[(g["model"],g["task"][:230]) for g in got] or (text[-1][:120] if text else ""),kinds,use,err,flush=True)
ts=[threading.Thread(target=run,args=(i,*x)) for i,x in enumerate(Q)]
for a in range(0,6,3):
    for t in ts[a:a+3]: t.start()
    for t in ts[a:a+3]: t.join()
