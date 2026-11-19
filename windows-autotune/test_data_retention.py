"""Bounded data volume, compaction, and atomic retention tests."""
from datetime import datetime,timedelta,timezone
from pathlib import Path
import csv
import tempfile
import unittest
from data_retention import append_csv,append_event

NOW=datetime.now(timezone.utc)
FIELDS=("checked_at","id","host","port","payout","tls","algorithm","coin","stratum_status","subscribe_ms")

class TestRetention(unittest.TestCase):
    def row(self,i,host="a.example",now=NOW):
        return dict(checked_at=(now+timedelta(seconds=i)).isoformat(),id="a",
                    host=host,port=3333,payout="solo",tls=False,
                    algorithm="SHA256d",coin="DGB",
                    stratum_status="subscribed",subscribe_ms=30+i%5)
    def test_many_samples_are_compacted_without_growth(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"samples.csv"
            for i in range(400):
                append_csv(path,FIELDS,self.row(-400+i),limit=12,max_bytes=3800,now=NOW)
            rows=list(csv.DictReader(path.open()))
            self.assertLessEqual(len(rows),12)
            self.assertLessEqual(path.stat().st_size,3800)
            self.assertEqual(rows[-1]["host"],"a.example")
    def test_old_history_migrates_to_bounded_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"legacy.csv"
            with path.open("w",newline="") as f:
                w=csv.DictWriter(f,fieldnames=FIELDS);w.writeheader()
                for i in range(1000):w.writerow(self.row(-1000+i))
            self.assertGreater(path.stat().st_size,65536)
            append_csv(path,FIELDS,self.row(0),max_bytes=3000,limit=15,now=NOW)
            self.assertLessEqual(path.stat().st_size,3000)
            self.assertLessEqual(len(list(csv.DictReader(path.open()))),15)
    def test_age_and_future_skew_are_filtered(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"age.csv"
            rows=[self.row(-30*86400),self.row(3600),self.row(-1)]
            for row in rows:
                append_csv(path,FIELDS,row,max_age_days=14,now=NOW)
            saved=list(csv.DictReader(path.open()))
            self.assertEqual(len(saved),1)
    def test_event_history_is_size_and_count_bounded(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"events.jsonl"
            for i in range(1200):
                append_event(path,{"at":NOW.isoformat(),"level":"info",
                                   "message":"X"*200+str(i)},limit=15,max_bytes=3200)
            self.assertLessEqual(path.stat().st_size,3200)
            self.assertLessEqual(len(path.read_text().splitlines()),15)
    def test_separate_endpoints_not_mixed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"samples.csv"
            for i in range(12):
                append_csv(path,FIELDS,self.row(-12+i,"a.example"),limit=5,now=NOW)
                append_csv(path,FIELDS,self.row(-12+i,"b.example"),limit=5,now=NOW)
            rows=list(csv.DictReader(path.open()))
            self.assertEqual(sum(r["host"]=="a.example" for r in rows),5)
            self.assertEqual(sum(r["host"]=="b.example" for r in rows),5)

if __name__=="__main__": unittest.main()
