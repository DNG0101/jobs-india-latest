"""Independently reported contract and boundary cases, with descriptive scenario IDs."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from src.api_client import retry_at
from src.config import load_config, validate
from src.errors import ConfigurationValidationError, JSONParsingError, StateCorruptionError
from src.identity import canonical_url
from src.json_input import visit_records
from src.ledger import IST, Ledger
from src import scheduler
from src.validation import scheduler_state


def cases(cls, check, rows):
    for name,*args in rows:
        def test(self,args=tuple(args)):
            check(self,*args)
        setattr(cls,"test_"+name,test)


class Configuration(unittest.TestCase):
    def contract(self,path,value,valid=False):
        cfg=load_config("tests/fixtures/remotive-config.json")
        section,key=path.split(".")
        cfg[section][key]=value
        if valid:
            self.assertEqual(validate(cfg)[section][key],value)
        else:
            with self.assertRaises(ConfigurationValidationError):
                validate(cfg)


cases(Configuration,Configuration.contract,[
    ("heartbeat_fraction","scraping.interval_minutes",31),("heartbeat_zero","scraping.interval_minutes",0),
    ("request_budget","scraping.maximum_source_requests_per_run",2),("enabled_string","scraping.enabled","false"),
    ("disabled_empty_endpoint","source.api_url","",True),("plain_http","source.api_url","http://example.org"),
    ("url_credentials","source.api_url","https://name:p@example.org"),("url_fragment","source.api_url","https://example.org/#abc"),
    ("invalid_port","source.api_url","https://example.org:99999"),("zero_port","source.api_url","https://example.org:0"),
    ("query_secret","source.query_parameters",{"api_key":"bad"}),("url_query_token","source.api_url","https://example.org/?access_token=bad"),
    ("header_injection","source.headers",{"Accept":"json\r\nx: 1"}),("authorization_in_config","source.headers",{"Authorization":"x"}),
    ("duplicate_header","source.headers",{"Accept":"a","accept":"b"}),("header_unicode","source.headers",{"Accept":"తెలుగు"}),
    ("unsupported_method","source.method","PUT"),("get_body","source.request_body",{}),
    ("unknown_adapter","source.adapter","spreadsheet"),("missing_source_id","source.source_id",""),
    ("reserved_secret","source.authentication_secret_name","GITHUB_TOKEN"),("named_secret","source.authentication_secret_name","SOURCE_FEED",True),
    ("root_path","extraction.records_path","",True),("empty_path_segment","extraction.records_path","jobs..list"),
    ("invalid_pointer","extraction.records_path","/foo~5"),("unknown_record_shape","extraction.record_structure","scalar"),
    ("required_unmapped","extraction.required_fields",["private"]),("empty_column","extraction.fields",{" ":"title"}),
    ("weak_identity","deduplication.fingerprint_fields",["title"]),("duplicate_priority","deduplication.identifier_priority",["job_id","job_id","fingerprint"]),
    ("missing_fallback","deduplication.identifier_priority",["job_id"]),("forgotten_expired","deduplication.remember_expired_records",False),
    ("expiry_refresh","deduplication.refresh_expiry_on_duplicate",True),("serial_reuse","serial_number.reuse_deleted_serial_numbers",True),
    ("renumber","serial_number.renumber_after_expiry",True),("disable_tls","safety.tls_verification",False),
    ("extra_source_retry","safety.source_request_retries",1),("follow_redirects","safety.allow_automatic_redirects",True),
    ("wire_limit","safety.maximum_response_size_mb",65),("inflation_limit","safety.maximum_decompressed_size_mb",65),
    ("depth_limit","safety.maximum_json_depth",129),("overall_deadline","safety.overall_request_timeout_seconds",181),
    ("read_exceeds_deadline","safety.read_timeout_seconds",181),("low_memory","optimization.memory_safety_limit_mb",255),
    ("disk_floor","optimization.minimum_free_disk_mb",127),("disk_ceiling","optimization.minimum_free_disk_mb",4097),
    ("batch_min_above_default","optimization.minimum_batch_size",2000),("batch_cap","optimization.maximum_batch_size",10001),
    ("tiny_viewport_threshold","optimization.frontend_virtualization_threshold",24),
    ("unbounded_retries","recovery.publication_max_retries",6),("long_backoff","recovery.retry_backoff_seconds",31),
    ("checkpoint_per_record","recovery.checkpoint_batch_size",1),("checkpoint_flood","recovery.checkpoint_interval_seconds",1),
    ("no_finalization_reserve","recovery.publication_reserve_seconds",60),("stall_exceeds_budget","recovery.maximum_stall_seconds",1000),
    ("invalid_sort","pagination.date_order","random"),("invalid_row_order","display.row_order","newest"),
    ("unsafe_copy_separator","copy.field_key_value_separators",{"title":"\n"}),("integration_off","future_integrations.whatsapp_enabled",True),
])


class JSONContracts(unittest.TestCase):
    def parse(self,body,path,mode,expected,depth=16):
        rows=[]
        with tempfile.TemporaryFile() as file:
            file.write(body if isinstance(body,bytes) else body.encode())
            def run():
                visit_records(file,{"records_path":path,"record_structure":mode},depth,lambda k,v:rows.append((k,v)))
            if expected is None:
                with self.assertRaises(JSONParsingError):
                    run()
            else:
                run()
                self.assertEqual(rows,expected)


cases(JSONContracts,JSONContracts.parse,[
    ("zero_bytes",b"","","array",None),("whitespace_only"," \n","","auto",None),
    ("missing_object_end",'{"jobs":[]',"jobs","array",None),("array_truncated","[1,2","","array",None),
    ("bad_escape",br'["\q"]',"","array",None),("invalid_utf8",b'["\xff"]',"","array",None),
    ("trailing_document","[][]","","array",None),("trailing_comma","[{},]","","array",None),
    ("comment","[/*x*/1]","","array",None),("number_nan","[NaN]","","array",None),
    ("number_infinity","[Infinity]","","array",None),("duplicate_nested",'[{"v":1,"v":2}]',"","array",None),
    ("duplicate_outside_path",'{"jobs":[],"x":0,"x":1}',"jobs","array",None),
    ("root_null","null","","auto",None),("scalar_in_path",'{"data":1}',"data.jobs","array",None),
    ("path_missing",'{"jobs":[]}',"vacancies","array",None),("map_expected",'[]',"","map",None),
    ("array_expected",'{}',"","array",None),("over_depth",'[[[]]]',"","array",None,2),
    ("at_depth",'[[]]',"","array",[(None,[])],2),("empty_array","[]","","array",[]),
    ("empty_map","{}","","map",[]),("empty_object","{}","","object",[(None,{})]),
    ("unicode_map",'{"తెలుగు":"日本"}',"","map",[("తెలుగు","日本")]),
    ("numeric_string_key",'{"01":false}',"","map",[("01",False)]),
    ("literal_slash",'{"a/b":[0]}',"/a~1b","array",[(None,0)]),
    ("literal_tilde",'{"a~b":[null]}',"/a~0b","array",[(None,None)]),
    ("literal_dot",'{"a.b":[true]}',"/a.b","array",[(None,True)]),
    ("array_index",'[{"jobs":[1]}]',"0.jobs","array",[(None,1)]),
    ("wildcard_empty",'{"regions":[]}',"regions.*.jobs","array",[]),
    ("ordered_dynamic_groups",'{"z":[2],"a":[1]}',"*","array",[(None,2),(None,1)]),
])


class IdentityURLs(unittest.TestCase):
    def normalize(self,value,expected):
        self.assertEqual(canonical_url(value),expected)


cases(IdentityURLs,IdentityURLs.normalize,[
    ("strip_tracking","https://x.org/a?id=1&utm_source=x","https://x.org/a?id=1"),
    ("encoded_tracker","https://x.org/a?%75tm_medium=x&id=7","https://x.org/a?id=7"),
    ("repeated_query","https://x.org/?a=1&a=2","https://x.org/?a=1&a=2"),
    ("preserve_nontracking_ref","https://x.org/?ref=dept","https://x.org/?ref=dept"),
    ("remove_remotive_ref","https://x.org/?ref=remotive.com","https://x.org/"),
    ("case_hostname","https://EXAMPLE.ORG","https://example.org/"),
    ("http_default_port","http://x.org:80","http://x.org/"),("tls_default_port","https://x.org:443","https://x.org/"),
    ("nonstandard_port","https://x.org:8443","https://x.org:8443/"),
    ("ipv6","https://[::1]:443/p","https://[::1]/p"),("fragment_route","https://x.org/#/17","https://x.org/#/17"),
    ("encoded_job_id","https://x.org/a%2Fb","https://x.org/a%2Fb"),("relative","/jobs/1",None),
    ("javascript","javascript:alert(1)",None),("userinfo","https://token@x.org/",None),
    ("invalid_port","https://x.org:no/",None),("non_string",3,None),
])


class Calendar(unittest.TestCase):
    def transition(self,day,next_day):
        first=datetime.fromisoformat(day+"T23:59:59").replace(tzinfo=IST)
        ledger=Ledger(":memory:")
        self.addCleanup(ledger.sql.close)
        for i,instant in enumerate((first,first+timedelta(seconds=1))):
            stamp=int(instant.timestamp())
            ledger.accept("live",(str(i),None,None,None),{"title":str(i)},stamp,stamp,True,set())
        self.assertEqual([(r["day"],r["serial"]) for r in ledger.rows("live")],[(day,1),(next_day,1)])


cases(Calendar,Calendar.transition,[
    ("ordinary_midnight","2026-12-02","2026-12-03"),("thirty_day_month","2026-04-30","2026-05-01"),
    ("thirty_one_day_month","2026-01-31","2026-02-01"),("nonleap_february","2026-02-28","2026-03-01"),
    ("leap_day_begins","2028-02-28","2028-02-29"),("leap_day_ends","2028-02-29","2028-03-01"),
    ("year_rollover","2026-12-31","2027-01-01"),("century_nonleap","2100-02-28","2100-03-01"),
])


class CheckpointMetadata(unittest.TestCase):
    def reject(self,key,value):
        state=scheduler.load()
        with self.assertRaises(StateCorruptionError):
            scheduler_state(dict(state,**{key:value}))


cases(CheckpointMetadata,CheckpointMetadata.reject,[
    ("future_schema","schema_version",2),("boolean_schema","schema_version",True),
    ("negative_failures","consecutive_failures",-1),("unknown_circuit","circuit","other"),
    ("boolean_last_success","last_success",True),("negative_next_eligibility","next_eligible",-1),
    ("unsigned_digest","pending_digest","x"),("non_boolean_pending","pending_publication",1),
    ("malformed_admission_times","remotive_attempts",["yesterday"]),("negative_retry","source_retry_at",-7),
    ("unknown_dataset","ingestion_progress",{"extra":{}}),("orphan_reservation","outstanding_request",True),
    ("bad_publication_date","published_dates",["2026/12/02"]),("invalid_run_id","last_run",17),
])


class RetryAfter(unittest.TestCase):
    def calculate(self,header,expected):
        self.assertEqual(retry_at(header,100),expected)


cases(RetryAfter,RetryAfter.calculate,[
    ("absent",None,0),("delta_zero","0",100),("delta_with_whitespace"," 3600 ",3700),
    ("absolute_date","Thu, 01 Jan 1970 00:05:00 GMT",300),("invalid_date","soon",0),
    ("negative_delta","-7",0),("fractional_delta","0.25",0),
])
