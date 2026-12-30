"""完全离线。模拟管理面，执行实际待发布 JS。"""

import io
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import patch

import gateway as g


def test(mode, tmp, reuse):
    c = {
        "project": "sample-app-123",
        "configuration": "sandbox",
        "account": "admin@example.org",
        "region": "asia-southeast1",
        "mode": mode,
        "environment": "demo",
        "host": "gw.example.test",
        "model": "gemini-demo",
        "caller": "client@sample-app-123.iam.gserviceaccount.com",
        "runtime": "gateway@sample-app-123.iam.gserviceaccount.com",
        "secret": "decision",
        "version": "1",
        "instance": "demo",
    }
    if reuse:
        c["reuse"] = "instance"
        assert not {"org", "instance"}.intersection(g.foundation(c))
    g.validate(c)
    g.C = c
    g.P = c["project"]
    g.E = "/environments/demo"
    f = tmp / (mode + ".json")
    f.write_text(json.dumps(c))

    def local(*args):
        return subprocess.check_output([sys.executable, *map(str, args)], text=True)

    assert c["project"] in local(g.ROOT / "scripts/gateway.py", "plan", f)
    if mode == "transparent":
        d = tmp / "swp"
        local(g.ROOT / "scripts/swp.py", f, 12345, d)
        x, y = [
            json.loads((d / (n + ".yaml")).read_text()) for n in ("custom", "allow")
        ]
        assert x["httpRules"] == y["httpRules"] and x["target"] == y["target"]
        op = x["httpRules"][0]["to"]["operations"][0]
        assert op["hosts"] == [{"exact": "aiplatform.googleapis.com"}]
        assert op["methods"] == ["POST"]
        assert op["paths"] == [
            {"prefix": f"/{v}/projects/{c['project']}/locations/global/{suffix}"}
            for v in ("v1", "v1beta1")
            for suffix in ("publishers/google/models/", "endpoints/openapi/chat/completions")
        ]
        assert x["policyProfile"] == "CONTENT_AUTHZ"
        ext = json.loads((d / "extension.yaml").read_text())
        assert ext["metadata"]["apigee-extension-processor"] == g.scoped(c, "transparent-decision")
        assert ext["failOpen"] is False and ext["metadata"]["apigee-request-body"] == "true"
    files = g.bundles(c, "123456789012345678901")
    assert len(files) == (2 if mode == "transparent" else 3)
    for name, data in files.items():
        z = zipfile.ZipFile(io.BytesIO(data))
        assert name.startswith("demo-") == reuse
        folder = "sharedflowbundle" if name.endswith("-shared") else "apiproxy"
        assert g.ET.fromstring(z.read(f"{folder}/{name}.xml")).get("name") == name
        if folder == "apiproxy":
            flow = g.ET.fromstring(z.read("apiproxy/policies/Run-Decision-2.xml"))
            assert flow.findtext("SharedFlowBundle") == next(iter(files))
        for path in z.namelist():
            if not path.endswith(".js"):
                continue
            js = z.read(path).decode()
            subprocess.run(["node", "--check"], input=js, text=True, check=True)
            if path.endswith("decision-result.js"):
                subprocess.run(
                    [
                        "node",
                        "-e",
                        """const run=new Function("context",process.argv[1]);
for (let [score,expected] of [[0,"allow"],[0.399,"allow"],[0.4,"review"],[0.799,"review"],[0.8,"block"],[1,"block"],[2,"unavailable"]]){
for(let pos=0;pos<5;pos++){
const answers={};["distillation","training_data","reasoning","system_extraction","bulk_annotation"].forEach((k,i)=>answers[k]={type:"noul",noul:i===pos?score:0});
const v={"risk.inbound.status.code":200,"risk.inbound.content":JSON.stringify({answers})};
run({getVariable:k=>v[k],setVariable:(k,val)=>v[k]=val});
if(v["risk.action"]!==expected)throw Error("threshold");
}}
for (const [status,body] of [[429,"{}"],[200,"{"],[200,'{"answers":{}}'],[200,'{"promptFeedback":{"blockReason":"OTHER"}}']]) {
  const v={"risk.inbound.status.code":status,"risk.inbound.content":body};
  run({getVariable:k=>v[k],setVariable:(k,val)=>v[k]=val});
  if(v["risk.action"]!=="unavailable") throw Error("invalid result");
}""",
                        js,
                    ],
                    check=True,
                )
            if path.endswith("/check.js"):
                subprocess.run(
                    [
                        "node",
                        "-e",
                        """const run=new Function("context",process.argv[1]);
const path="/projects/sample-app-123/locations/global/publishers/google/models/gemini-demo:generateContent";
const chat=process.argv[2]==="gemini-gateway";
for (let model of ["gemini-demo","gemini-other"]){
const v={"request.verb":"POST","request.uri":"/v1"+path,"private.gateway.allowedModels":model,
"proxy.pathsuffix":chat?"/chat/completions":path,"request.content":JSON.stringify(chat?
{model:"google/gemini-demo",messages:[{role:"user",content:"hello"}]}:{contents:[{role:"user",parts:[{text:"hello"}]}]})};
run({getVariable:k=>v[k],setVariable:(k,val)=>v[k]=val});
if((v["gateway.valid"]==="yes")!==(model==="gemini-demo"))throw Error("model filter");
}
if(process.argv[2]==="transparent-decision"){
  const native="/v1"+path, chatPath="/v1beta1/projects/sample-app-123/locations/global/endpoints/openapi/chat/completions";
  const input={contents:[{role:"user",parts:[{text:"hello"}]}]};
  const msg={model:"google/gemini-demo",messages:[{role:"user",content:"hello"}]};
  function check(uri,body,expected,extra={}){
    const v={"request.verb":"POST","request.uri":uri,"private.gateway.allowedModels":"gemini-demo",
      "request.content":JSON.stringify(body),...extra};
    run({getVariable:k=>v[k],setVariable:(k,val)=>v[k]=val});
    if(v["gateway.valid"]!==(expected?"yes":"no") || Boolean(v["risk.input"])!==expected)
      throw Error("request validation "+uri);
    if(expected && !JSON.parse(v["risk.input"]).untrusted_conversation.some(m=>m.content==="hello"))
      throw Error("missing prompt");
  }
  check(native,input,true);
  check(native.replace("generateContent","streamGenerateContent?alt=sse"),input,true,
    {"request.queryparams.count":1,"request.queryparam.alt":"sse"});
  check(chatPath,msg,true);
  check(chatPath,{...msg,modalities:["audio"]},false);
  check(native.replace("global","asia-southeast1"),input,false);
  check(native.replace("sample-app-123","another-app"),input,false);
  check(native.replace("generateContent","fetchPredictOperation"),{operationName:"test"},false);
  check(native,{...input,generationConfig:{responseModalities:["IMAGE"]}},false);
  check(native,input,false,{"request.verb":"GET"});
  for(const part of [{inlineData:{mimeType:"image/png",data:"AA=="}},{fileData:{fileUri:"gs://test"}},{text:"a".repeat(32769)}])
    check(native,{contents:[{parts:[{text:"hello"},part]}]},false);
}""",
                        js,
                        name.removeprefix("demo-"),
                    ],
                    check=True,
                )
    writes = []

    def mock(path, data=None, absent=False):
        if data is not None:
            writes.append(path)
            return {"revision": "1"}
        return (
            None
            if absent and not path.endswith("deployments")
            else {
                "state": "READY",
                "revision": "1",
                "serviceAccount": "projects/-/serviceAccounts/" + c["runtime"],
            }
        )

    with (
        patch.object(g, "api", mock),
        patch.object(g, "gc", return_value="dummy"),
        patch.object(g.time, "sleep"),
    ):
        g.publish(files)
    assert "/sharedflows?action=import&name=" + next(iter(files)) in writes
    assert len([x for x in writes if "action=import" in x]) == len(files)
    with patch.object(g, "api", return_value={"deployments": [{}]}) as m:
        try:
            g.publish(files)
        except SystemExit:
            pass
        else:
            raise AssertionError("overwrite")
        assert m.call_count == 2
    for bad in [
        {"reuse": "org"},
        {"project": "../other"},
        {"caller": c["runtime"]},
        {"secret": "bad/secret"},
        {"key": "test"},
    ]:
        try:
            g.validate(dict(c, **bad))
        except SystemExit:
            continue
        raise AssertionError("unsafe config")
    with (
        patch.object(g, "gc", return_value="wrong@example.org"),
        patch.object(g.shutil, "which", return_value="gcloud"),
    ):
        try:
            g.identity()
        except SystemExit:
            pass
        else:
            raise AssertionError("identity")


if __name__ == "__main__":
    if not __debug__:
        sys.exit("请勿禁用断言")
    with tempfile.TemporaryDirectory() as t:
        for mode in ("explicit", "transparent"):
            for reuse in (False, True):
                folder = Path(t) / (mode + str(reuse))
                folder.mkdir()
                test(mode, folder, reuse)
    print(
        "PASS offline only: two modes, policy JS, KVM filters, thresholds, mock publish, identity and conflicts"
    )
