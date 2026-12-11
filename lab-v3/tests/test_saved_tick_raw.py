import gzip,hashlib,io,json,zipfile
import pytest
from mel.intraday import saved_raw

def test_saved_tick_can_be_read_from_durable_archive_without_network(tmp_path):
    blob=b'original official archive bytes';sha=hashlib.sha256(blob).hexdigest();directory=tmp_path/'data/raw-archives';directory.mkdir(parents=True)
    with zipfile.ZipFile(directory/'part.zip','w') as z:z.writestr(sha+'.gz',gzip.compress(blob))
    (directory/'manifest.json').write_text(json.dumps({'files':{sha+'.gz':'part.zip'}}))
    assert saved_raw(tmp_path,sha)==blob
    with pytest.raises(ValueError):saved_raw(tmp_path,'../escape')
    (directory/'manifest.json').write_text(json.dumps({'files':{sha+'.gz':'../escape.zip'}}))
    with pytest.raises(ValueError):saved_raw(tmp_path,sha)

def test_bad_cached_digest_is_rejected(tmp_path):
    d=tmp_path/'data/raw';d.mkdir(parents=True);sha='0'*64;(d/(sha+'.gz')).write_bytes(gzip.compress(b'wrong'))
    with pytest.raises(ValueError,match='digest'):saved_raw(tmp_path,sha)
