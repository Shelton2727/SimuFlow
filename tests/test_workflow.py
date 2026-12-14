import csv
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from simuflow.core import ingest, load_batch, ValidationError
from simuflow.workflow import (grid, create_plan, execute_plan, export_features,
                               adapt_csv, report, write_json)
from simuflow.surrogate import evaluate_and_rank
from simuflow.desktop import run_project


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def plan(self, axes):
        source, plan = self.root / "grid.json", self.root / "plan.json"
        write_json(source, axes)
        create_plan(source, plan)
        return plan

    def test_grid(self):
        self.assertEqual(grid({"b":[1,2],"a":[3,4]}),
                         [{"a":3,"b":1},{"a":3,"b":2},{"a":4,"b":1},{"a":4,"b":2}])

    def test_grid_rejects_invalid(self):
        for spec in ({"x":[True]}, {"x":[1,1]}, {"x":[]}, {"x":list(range(1001))}):
            with self.subTest(spec=str(spec)[:40]), self.assertRaises(ValidationError):
                grid(spec)

    def test_complete_workflow(self):
        plan = self.plan({"amplitude":[1,2], "tau":[2,3], "offset":[10]})
        root = self.root / "batch"
        result = execute_plan(plan, root, count=3)
        self.assertEqual(result["runs"], 4)
        self.assertEqual(len(load_batch(root/"manifest.json")), 4)
        db = self.root/"data.sqlite"
        self.assertEqual(ingest(root/"manifest.json", db)["inserted"], 4)
        self.assertEqual(ingest(root/"manifest.json", db)["skipped"], 4)
        output = self.root/"features.csv"
        self.assertEqual(export_features(db,output)["rows"], 4)
        self.assertIn("signal:response:final",output.read_text())
        page = self.root/"report.html"
        self.assertEqual(report(db,page)["runs"],4)
        self.assertIn("<polyline",page.read_text())
        with self.assertRaises(FileExistsError):
            execute_plan(plan, root)

    def test_failed_run_not_published(self):
        plan = self.plan({"amplitude":[1], "tau":[-2,2], "offset":[10]})
        root = self.root/"batch"
        with self.assertRaisesRegex(ValidationError,"incomplete"):
            execute_plan(plan,root)
        self.assertFalse((root/"manifest.json").exists())
        receipts = json.loads((root/"receipts.json").read_text())
        self.assertEqual([r["status"] for r in receipts],["failed","passed"])

    def test_driver_contract(self):
        plan = self.plan({"amplitude":[2]})
        root = self.root/"batch"
        driver = Path(__file__).resolve().parents[1]/"examples"/"driver.py"
        execute_plan(plan,root,count=3,driver=driver)
        self.assertEqual(len(load_batch(root/"manifest.json")),1)

    def test_bad_driver_no_manifest(self):
        plan = self.plan({"amplitude":[2]})
        driver = self.root/"bad.py"
        driver.write_text("raise SystemExit(7)",encoding="utf-8")
        root = self.root/"batch"
        with self.assertRaises(ValidationError):
            execute_plan(plan,root,driver=driver)
        self.assertFalse((root/"manifest.json").exists())
        self.assertIn("returned 7",(root/"receipts.json").read_text())

    def test_adapt(self):
        source, mapping, dest = (self.root/p for p in ("source.csv","map.json","result.csv"))
        source.write_text("T [s],X,unused\n0,20,a\n1,21,b\n",encoding="utf-8")
        write_json(mapping,{"time":"T [s]","temperature":"X"})
        self.assertEqual(adapt_csv(source,dest,mapping)["rows"],2)
        with dest.open(newline="") as handle:
            self.assertEqual(next(csv.reader(handle)),["time","temperature"])
        with self.assertRaises(FileExistsError):
            adapt_csv(source,dest,mapping)

    @unittest.skipUnless(importlib.util.find_spec("sklearn") is not None, "optional ML extra")
    def test_surrogate_grouped_ranking(self):
        source, candidate = self.root/"features.csv",self.root/"candidates.csv"
        source.write_text("x,y\n"+"".join(f"{i},{2*i}\n{i},{2*i}\n" for i in range(12)))
        candidate.write_text("x\n1\n5\n99\n")
        result = evaluate_and_rank(source,candidate,["x"],"y",model="ridge")
        self.assertEqual(result["excluded_candidate_rows"],[3])
        self.assertEqual(result["accepted_candidates"],2)
        self.assertEqual(result["ranked"][0]["candidate_row"],1)
        self.assertEqual(result["evaluation"]["train_designs"]+result["evaluation"]["test_designs"],12)
        self.assertLess(result["evaluation"]["metrics"]["mae"],result["evaluation"]["mean_baseline"]["mae"])

    def test_multiple_batches_and_parallel_idempotence(self):
        plan = self.plan({"amplitude":[1,2],"tau":[2],"offset":[10]})
        first, second, third = (self.root/p for p in ("first","second","third"))
        a = execute_plan(plan,first,count=3,workers=2)
        b = execute_plan(plan,second,count=3,workers=1)
        self.assertEqual(a["batch_sha256"],b["batch_sha256"])
        db = self.root/"multi.sqlite"
        self.assertEqual(ingest(first/"manifest.json",db)["inserted"],2)
        self.assertEqual(ingest(second/"manifest.json",db)["skipped"],2)
        c = execute_plan(plan,third,count=4,workers=2)
        self.assertNotEqual(a["batch_sha256"],c["batch_sha256"])
        self.assertEqual(ingest(third/"manifest.json",db)["inserted"],2)

    def test_desktop_orchestrator_without_display(self):
        path=self.root/"project"
        result=run_project(path,{"amplitude":[1,2],"tau":[2],"offset":[10]},count=3,workers=2)
        self.assertTrue(result.is_file())
        self.assertTrue((path/"features.csv").is_file())

if __name__ == "__main__":
    unittest.main()
