"""Optional local Tk launcher for parameter sweeps and report generation."""
import argparse
import json
import queue
import threading
import webbrowser
from pathlib import Path
from .core import ingest
from .workflow import create_plan, execute_plan, export_features, grid, report, write_json
from .surrogate import evaluate_and_rank

DEFAULT_GRID = {"amplitude": [10,15,20,25], "offset": [18,20], "tau": [5,10,15]}

def run_project(workspace, axes, *, step=1.0, count=21, workers=1,
                driver=None, signals=None, candidates=None, features=None,
                target=None, model="extra-trees", objective="min",
                progress=lambda msg: None):
    grid(axes)
    root = Path(workspace).resolve()
    root.mkdir(exist_ok=False)
    progress("Creating parameter plan")
    write_json(root/"grid.json",axes)
    create_plan(root/"grid.json",root/"plan.json")
    progress("Running batch and validating results")
    execute_plan(root/"plan.json",root/"batch",step=step,count=count,
                 driver=driver,signals=signals,workers=workers)
    progress("Indexing and exporting")
    ingest(root/"batch"/"manifest.json",root/"results.sqlite")
    export_features(root/"results.sqlite",root/"features.csv")
    report(root/"results.sqlite",root/"report.html")
    if candidates:
        progress("Evaluating surrogate and ranking candidates")
        result=evaluate_and_rank(root/"features.csv",candidates,features,target,model,objective)
        write_json(root/"ranking.json",result)
    return root/"report.html"

def main(argv=None):
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    try:
        import tkinter as tk
        from tkinter import ttk, filedialog, messagebox
        root=tk.Tk()
    except Exception as exc:
        print(f"Cannot open Tk desktop: {exc}. Use the CLI instead.")
        return 2
    root.title("SimuFlow — local workflow")
    root.geometry("790x640")
    frame=ttk.Frame(root,padding=15); frame.pack(fill="both",expand=True)
    frame.columnconfigure(1,weight=1)
    fields=[
        ("parent","Output parent",str(Path.cwd()),"dir"),
        ("name","New workspace","simuflow-demo",None),
        ("step","Time step","1",None),
        ("count","Points","21",None),
        ("workers","Local workers (1–8)","1",None),
        ("driver","Trusted Python driver (optional)","","file"),
        ("signals","Signal names","response",None),
        ("candidates","Candidate CSV (optional ML)","","file"),
        ("features","ML features","param:amplitude,param:offset,param:tau",None),
        ("target","ML target","signal:response:final",None),
        ("model","ML model","extra-trees",None),
        ("objective","Objective","min",None),
    ]
    values={}
    def choose(key,kind):
        p=filedialog.askdirectory() if kind=="dir" else filedialog.askopenfilename()
        if p: values[key].set(p)
    ttk.Label(frame,text="Synthetic default example; only execute trusted local drivers.").grid(row=0,column=0,columnspan=3,sticky="w")
    for i,(key,label,default,pick) in enumerate(fields,1):
        values[key]=tk.StringVar(value=default)
        ttk.Label(frame,text=label).grid(row=i,column=0,sticky="w",pady=2)
        ttk.Entry(frame,textvariable=values[key]).grid(row=i,column=1,sticky="ew",padx=6)
        if pick: ttk.Button(frame,text="Browse",command=lambda k=key,p=pick:choose(k,p)).grid(row=i,column=2)
    ttk.Label(frame,text="Parameter grid JSON").grid(row=13,column=0,sticky="nw")
    editor=tk.Text(frame,height=6,width=40); editor.insert("1.0",json.dumps(DEFAULT_GRID,indent=2))
    editor.grid(row=13,column=1,columnspan=2,sticky="ew")
    status=tk.StringVar(value="Ready. Existing files will not be overwritten.")
    ttk.Label(frame,textvariable=status,wraplength=680).grid(row=15,column=0,columnspan=3,sticky="w",pady=8)
    messages=queue.Queue()
    state={"running":False,"report":None}
    def split(s): return [x.strip() for x in s.split(",") if x.strip()]
    def start():
        try:
            a={k:v.get().strip() for k,v in values.items()}
            name=a["name"]
            if not name or name in (".","..") or any(c in name for c in "/\\:"):
                raise ValueError("Use a single new workspace folder name")
            axes=json.loads(editor.get("1.0","end"))
            options=dict(step=float(a["step"]),count=int(a["count"]),workers=int(a["workers"]),
                         driver=a["driver"] or None,signals=split(a["signals"]),
                         candidates=a["candidates"] or None,features=split(a["features"]),
                         target=a["target"],model=a["model"],objective=a["objective"])
            workspace=Path(a["parent"])/name
            if options["driver"] and not messagebox.askyesno("Trusted driver","Run this script with your account permissions?"): return
        except (ValueError,OSError) as exc:
            messagebox.showerror("Invalid input",str(exc)); return
        state.update(running=True,report=None)
        button.config(state="disabled"); open_button.config(state="disabled")
        def task():
            try:
                path=run_project(workspace,axes,**options,progress=lambda msg:messages.put(("status",msg)))
                messages.put(("done",path))
            except Exception as exc:
                messages.put(("error",str(exc)))
        threading.Thread(target=task,daemon=False).start()
    def poll():
        try:
            while True:
                kind,value=messages.get_nowait()
                if kind=="status": status.set(value)
                else:
                    state["running"]=False; button.config(state="normal")
                    if kind=="done":
                        state["report"]=value; status.set(f"Complete: {value}"); open_button.config(state="normal")
                    else: status.set(f"Failed: {value}")
        except queue.Empty: pass
        root.after(150,poll)
    def close():
        if state["running"]: messagebox.showinfo("Running","Close after the workflow finishes.")
        else: root.destroy()
    button=ttk.Button(frame,text="Run workflow",command=start); button.grid(row=14,column=1,sticky="w")
    open_button=ttk.Button(frame,text="Open report",state="disabled",command=lambda:webbrowser.open(state["report"].as_uri()) if state["report"] else None)
    open_button.grid(row=14,column=2)
    root.protocol("WM_DELETE_WINDOW",close); root.after(150,poll); root.mainloop()
    return 0

if __name__=="__main__":
    raise SystemExit(main())
