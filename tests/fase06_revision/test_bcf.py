"""``write_bcf`` en un sistema de ficheros que solo admite escritura secuencial, como los Volumes de Unity Catalog.

En Databricks, las rev2 con revisión anterior acababan en DEAD_LETTER con ``OSError: [Errno 95] Operation not
supported``: ``zipfile`` vuelve atrás a reescribir cabeceras y ``/Volumes/...`` no lo permite.

Viene de hack-tc03: ``tests/test_bcf_volumes.py`` (el ``Assembly`` llega de la fase 04).
"""
import errno
import io
import zipfile

from vellum.core.contrato import muestras as samples
from vellum.core.contrato import esquema as S
from vellum.fase06_revision.delta import diff
from vellum.fase06_revision.delta.impacto import summarize
from vellum.fase04_motor_ifc.geometria import build_assembly
from vellum.fase06_revision.delta.bcf import write_bcf


class _SoloSecuencial(io.RawIOBase):
    """Como el FUSE de /Volumes: escribir en una posición anterior al final da EOPNOTSUPP."""

    def __init__(self, f):
        self.f, self.fin = f, f.tell()

    def writable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.f.tell()

    def seek(self, pos, whence=0):
        return self.f.seek(pos, whence)

    def write(self, b):
        if self.f.tell() < self.fin:
            raise OSError(errno.EOPNOTSUPP, "Operation not supported")
        n = self.f.write(b)
        self.fin = max(self.fin, self.f.tell())
        return n

    def flush(self):
        if not self.f.closed:
            self.f.flush()

    def close(self):
        if not self.f.closed:
            self.f.close()
        super().close()


def _rev_b():
    b = samples.vertical_vessel()
    b.rev = "B"
    for n in b.nozzles:
        if n.elevation.value is not None:
            n.elevation = S.length(n.elevation.value + 150)
    return b


def test_bcf_se_escribe_en_un_volume(vessel, tmp_path, monkeypatch):
    vol = tmp_path / "Volumes"
    real_open = io.open

    def open_vol(file, mode="r", *a, **k):
        f = real_open(file, mode, *a, **k)
        if "b" in mode and any(c in mode for c in "wa+") and str(file).startswith(str(vol)):
            return _SoloSecuencial(f)
        return f

    monkeypatch.setattr(io, "open", open_vol)
    b = _rev_b()
    delta = diff(vessel, b)
    assert delta.changes
    out = write_bcf(delta, b, vol / "reports" / "changes.bcf", summary=summarize(delta, b, vessel),
                    assembly=build_assembly(b))
    monkeypatch.setattr(io, "open", real_open)

    with zipfile.ZipFile(out) as z:
        assert z.testzip() is None
        names = z.namelist()
    assert "bcf.version" in names
    assert sum(n.endswith("/markup.bcf") for n in names) == len(delta.changes) + len(delta.pending)
