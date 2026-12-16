import { CheckCircle2, Eye, Loader2, Plus, Save, Wand2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api";
import { TestSummary } from "../components/EndpointForm";
import { MappingEditor, PreviewTable, mappingProblems } from "../components/MappingEditor";
import { platformLabel } from "../format";
import type { ConnectionDetail, EndpointDraft, Mapping, Preview } from "../setupTypes";
import { useDashboard } from "../state";
import type { Connection } from "../types";
import { editable, useEndpointTest } from "./ConnectionEditor";

export function FieldMapping() {
  const { refresh } = useDashboard();
  const [params, setParams] = useSearchParams();
  const tests = useEndpointTest();
  const [connections, setConnections] = useState<Connection[] | null>(null);
  const [detail, setDetail] = useState<ConnectionDetail | null>(null);
  const [source, setSource] = useState<EndpointDraft | null>(null);
  const [destination, setDestination] = useState<EndpointDraft | null>(null);
  const [mapping, setMapping] = useState<Mapping | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const selected = params.get("c") ?? connections?.[0]?.id ?? "";

  useEffect(() => {
    api.integrations().then(setConnections).catch((e: Error) => setError(e.message));
  }, []);

  useEffect(() => {
    if (!selected) return;
    let cancelled = false;
    setDetail(null); setMapping(null); setPreview(null); setSaved(false); setError(null);
    api.connection(selected).then((d) => {
      if (cancelled) return;
      const src = editable(d.source);
      const dst = editable(d.destination);
      setDetail(d); setSource(src); setDestination(dst); setMapping(d.mapping);
      void tests.run("source", src);
      void tests.run("destination", dst);
    }).catch((e: Error) => { if (!cancelled) setError(e.message); });
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selected]);

  const labels: [string, string] = [
    source ? (source.preset !== "custom" ? platformLabel(source.preset) : source.name) : "Source",
    destination ? (destination.preset !== "custom" ? platformLabel(destination.preset)
                                                    : destination.name) : "Destination",
  ];
  const srcResult = tests.results.source ?? null;
  const dstResult = tests.results.destination ?? null;
  const problems = mapping ? mappingProblems(mapping) : [];

  const act = async (what: string, action: () => Promise<void>) => {
    setBusy(what); setError(null);
    try { await action(); } catch (e) { setError((e as Error).message); } finally { setBusy(null); }
  };
  const suggest = () => act("suggest", async () => {
    if (!source || !destination) return;
    setMapping(await api.suggest(srcResult?.discovery ?? null, dstResult?.discovery ?? null,
                                 source.preset, destination.preset));
    setPreview(null);
  });
  const runPreview = () => act("preview", async () => {
    if (source && destination && mapping) setPreview(await api.preview(source, destination, mapping));
  });
  const save = () => act("save", async () => {
    if (!detail || !source || !destination || !mapping) return;
    await api.updateConnection(detail.id, {
      name: detail.name, interval_minutes: detail.interval_minutes, data_types: detail.data_types,
      source, destination, mapping });
    setSaved(true);
    refresh();
  });

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Field Mapping</h1>
          <p className="muted">Which field on one side matches which field on the other.</p>
        </div>
        {connections && connections.length > 0 && (
          <label className="inline-field">
            <span className="muted small">Connection</span>
            <select className="select" value={selected} aria-label="Connection"
                    onChange={(e) => setParams({ c: e.target.value })}>
              {connections.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </label>
        )}
      </div>
      {error && <div className="banner-error" role="alert">{error}</div>}

      {connections?.length === 0 && (
        <section className="card coming">
          <h2>No connections yet</h2>
          <p>Add a connection first; you choose its fields while adding it.</p>
          <Link to="/connections/new" className="btn btn-primary"><Plus size={16} aria-hidden /> Add connection</Link>
        </section>
      )}
      {selected && !detail && !error && (
        <div className="loading"><Loader2 className="spin" aria-hidden /> Loading…</div>
      )}

      {detail && (
        <section className="card">
          <div className="card-head">
            <div className="sample-status">
              <div><span className="muted small">{labels[0]}: </span><TestSummary result={srcResult} /></div>
              <div><span className="muted small">{labels[1]}: </span><TestSummary result={dstResult} /></div>
            </div>
            <div className="card-tools">
              <button type="button" className="btn btn-ghost btn-small" onClick={suggest}
                      disabled={busy !== null}>
                <Wand2 size={15} aria-hidden /> Suggest
              </button>
              <button type="button" className="btn btn-ghost btn-small" onClick={runPreview}
                      disabled={busy !== null || !mapping || problems.length > 0}>
                {busy === "preview" ? <Loader2 size={15} className="spin" aria-hidden />
                  : <Eye size={15} aria-hidden />} Preview with real data
              </button>
              <button type="button" className="btn btn-primary btn-small" onClick={save}
                      disabled={busy !== null || !mapping || problems.length > 0}>
                {busy === "save" ? <Loader2 size={15} className="spin" aria-hidden />
                  : <Save size={15} aria-hidden />} Save
              </button>
            </div>
          </div>
          {saved && (
            <p className="saved" role="status"><CheckCircle2 size={15} aria-hidden /> Saved. A new
              check is running with these fields.</p>
          )}
          {mapping ? (
            <MappingEditor value={mapping} labels={labels} preview={preview}
                           source={srcResult?.discovery ?? null}
                           destination={dstResult?.discovery ?? null}
                           onChange={(m) => { setMapping(m); setPreview(null); setSaved(false); }} />
          ) : (
            <p className="muted">This connection has no field mapping yet.{" "}
              <button type="button" className="btn btn-ghost btn-small" onClick={suggest}>
                <Wand2 size={15} aria-hidden /> Suggest one</button></p>
          )}
          {preview && <PreviewTable preview={preview} labels={labels} />}
          {mapping && problems.length > 0 && (
            <ul className="problems">{problems.map((p) => <li key={p}>{p}</li>)}</ul>
          )}
        </section>
      )}
    </div>
  );
}
