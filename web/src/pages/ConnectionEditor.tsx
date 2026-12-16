import { ArrowLeft, ArrowRight, Eye, Loader2, Save, Wand2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api";
import { EndpointForm, fromPreset } from "../components/EndpointForm";
import { MappingEditor, PreviewTable, mappingProblems } from "../components/MappingEditor";
import { platformLabel } from "../format";
import type {
  ConnectionDetail, EndpointDraft, Mapping, Preset, Preview, TestResult,
} from "../setupTypes";
import { useDashboard } from "../state";
import { INTERVALS, intervalLabel } from "./Connections";

const STEPS = ["Source API", "Destination API", "Fields to compare", "Name and schedule"];

/** Draft as the form edits it: saved secrets are never sent back, so start empty. */
export function editable(d: EndpointDraft): EndpointDraft {
  return { ...d, headers: d.headers ?? {}, auth: { ...d.auth, secret: "", username: "" } };
}

/** Test an endpoint and keep its result (used by the editor and the mapping page). */
export function useEndpointTest() {
  const [results, setResults] = useState<Record<string, TestResult | null>>({});
  const [testing, setTesting] = useState<Record<string, boolean>>({});
  const run = async (side: string, draft: EndpointDraft) => {
    setTesting((t) => ({ ...t, [side]: true }));
    try {
      const result = await api.testEndpoint(draft);
      setResults((r) => ({ ...r, [side]: result }));
      return result;
    } catch (e) {
      const failed = { ok: false, message: (e as Error).message, hint: "The test could not run." };
      setResults((r) => ({ ...r, [side]: failed }));
      return failed;
    } finally {
      setTesting((t) => ({ ...t, [side]: false }));
    }
  };
  const clear = (side: string) => setResults((r) => ({ ...r, [side]: null }));
  return { results, testing, run, clear };
}

export function ConnectionEditor() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { refresh } = useDashboard();
  const tests = useEndpointTest();
  const [presets, setPresets] = useState<Preset[]>([]);
  const [detail, setDetail] = useState<ConnectionDetail | null>(null);
  const [step, setStep] = useState(0);
  const [source, setSource] = useState<EndpointDraft | null>(null);
  const [destination, setDestination] = useState<EndpointDraft | null>(null);
  const [mapping, setMapping] = useState<Mapping | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [name, setName] = useState("");
  const [nameTouched, setNameTouched] = useState(false);
  const [interval, setIntervalMinutes] = useState(5);
  const [dataTypes, setDataTypes] = useState("Products");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const list = await api.presets();
        if (cancelled) return;
        setPresets(list);
        if (id) {
          const d = await api.connection(id);
          if (cancelled) return;
          const src = editable(d.source);
          const dst = editable(d.destination);
          setDetail(d);
          setSource(src);
          setDestination(dst);
          setMapping(d.mapping);
          setName(d.name);
          setNameTouched(true);
          setIntervalMinutes(d.interval_minutes);
          setDataTypes(d.data_types);
          void tests.run("source", src);
          void tests.run("destination", dst);
        } else {
          const pick = (pid: string) => list.find((p) => p.id === pid) ?? list[list.length - 1];
          setSource(fromPreset(pick("demo_shop")));
          setDestination(fromPreset(pick("demo_marketplace")));
        }
      } catch (e) {
        if (!cancelled) setError((e as Error).message);
      }
    })();
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  const label = (d: EndpointDraft | null, fallback: string) =>
    d ? (d.preset !== "custom" ? platformLabel(d.preset) : d.name) || fallback : fallback;
  const labels: [string, string] = [label(source, "Source"), label(destination, "Destination")];
  const suggestedName = `${labels[0]} → ${labels[1]}`;
  useEffect(() => { if (!nameTouched) setName(suggestedName); }, [suggestedName, nameTouched]);

  if (error && !source) return <div className="page"><div className="banner-error" role="alert">{error}</div></div>;
  if (!source || !destination) {
    return <div className="page"><div className="loading"><Loader2 className="spin" aria-hidden /> Loading…</div></div>;
  }

  const srcResult = tests.results.source ?? null;
  const dstResult = tests.results.destination ?? null;
  const problems = mapping ? mappingProblems(mapping) : ["Choose the fields to compare."];
  const canNext = [srcResult?.ok, dstResult?.ok, problems.length === 0, true][step];

  const changeSource = (d: EndpointDraft) => { setSource(d); tests.clear("source"); setPreview(null); };
  const changeDestination = (d: EndpointDraft) => {
    setDestination(d); tests.clear("destination"); setPreview(null);
  };

  const suggest = async () => {
    setBusy("suggest");
    setError(null);
    try {
      setMapping(await api.suggest(srcResult?.discovery ?? null, dstResult?.discovery ?? null,
                                   source.preset, destination.preset));
      setPreview(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const goTo = async (next: number) => {
    setError(null);
    if (next === 2 && !mapping) await suggest();
    setStep(next);
  };

  const runPreview = async () => {
    if (!mapping) return;
    setBusy("preview");
    setError(null);
    try {
      setPreview(await api.preview(source, destination, mapping));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const save = async () => {
    if (!mapping) return;
    setBusy("save");
    setError(null);
    const draft = { name: name.trim(), interval_minutes: interval, data_types: dataTypes,
                    source, destination, mapping };
    try {
      if (id) await api.updateConnection(id, draft);
      else await api.createConnection(draft);
      refresh();
      navigate("/connections");
    } catch (e) {
      setError((e as Error).message);
      setBusy(null);
    }
  };

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <Link to="/connections" className="link small"><ArrowLeft size={13} aria-hidden /> Connections</Link>
          <h1>{id ? `Edit ${detail?.name ?? "connection"}` : "Add connection"}</h1>
          {detail && !detail.managed && (
            <p className="muted small">This connection was set up from a YAML file. Saving here
              keeps that file unchanged and stores the new settings beside it.</p>
          )}
        </div>
      </div>

      <ol className="stepper">
        {STEPS.map((s, i) => (
          <li key={s} aria-current={i === step ? "step" : undefined}
              className={i < step ? "done" : i === step ? "current" : ""}>
            <button type="button" disabled={i > step && !(id && srcResult?.ok && dstResult?.ok)}
                    onClick={() => goTo(i)}>
              <span className="step-num">{i + 1}</span>{s}
            </button>
          </li>
        ))}
      </ol>

      <section className="card">
        {step === 0 && (
          <EndpointForm side="source" value={source} onChange={changeSource} presets={presets}
                        result={srcResult} testing={Boolean(tests.testing.source)}
                        onTest={() => tests.run("source", source)} />
        )}
        {step === 1 && (
          <EndpointForm side="destination" value={destination} onChange={changeDestination}
                        presets={presets} result={dstResult}
                        testing={Boolean(tests.testing.destination)}
                        onTest={() => tests.run("destination", destination)} />
        )}
        {step === 2 && (
          <>
            <div className="card-head">
              <div>
                <h2>Which fields mean the same thing?</h2>
                <p className="muted small">Pick the matching field on each side. Values are
                  compared exactly; differences become issues.</p>
              </div>
              <div className="card-tools">
                <button type="button" className="btn btn-ghost btn-small" onClick={suggest}
                        disabled={busy !== null}>
                  <Wand2 size={15} aria-hidden /> Suggest again
                </button>
                <button type="button" className="btn btn-ghost btn-small" onClick={runPreview}
                        disabled={busy !== null || problems.length > 0}>
                  {busy === "preview" ? <Loader2 size={15} className="spin" aria-hidden />
                    : <Eye size={15} aria-hidden />} Preview with real data
                </button>
              </div>
            </div>
            {mapping ? (
              <MappingEditor value={mapping} labels={labels} preview={preview}
                             source={srcResult?.discovery ?? null}
                             destination={dstResult?.discovery ?? null}
                             onChange={(m) => { setMapping(m); setPreview(null); }} />
            ) : <div className="loading"><Loader2 className="spin" aria-hidden /> Suggesting…</div>}
            {preview && <PreviewTable preview={preview} labels={labels} />}
            {mapping && problems.length > 0 && (
              <ul className="problems">{problems.map((p) => <li key={p}>{p}</li>)}</ul>
            )}
          </>
        )}
        {step === 3 && (
          <div className="form-grid">
            <div className="field">
              <label htmlFor="conn-name">Connection name</label>
              <input id="conn-name" className="input" value={name} maxLength={80}
                     onChange={(e) => { setName(e.target.value); setNameTouched(true); }} />
            </div>
            <div className="field">
              <label htmlFor="conn-interval">Check every</label>
              <select id="conn-interval" className="input" value={interval}
                      onChange={(e) => setIntervalMinutes(Number(e.target.value))}>
                {(INTERVALS.includes(interval) ? INTERVALS : [...INTERVALS, interval])
                  .map((m) => <option key={m} value={m}>{intervalLabel(m)}</option>)}
              </select>
            </div>
            <div className="field">
              <label htmlFor="conn-types">What is checked</label>
              <input id="conn-types" className="input" value={dataTypes} maxLength={120}
                     onChange={(e) => setDataTypes(e.target.value)} />
              <span className="field-hint">Shown on the Overview, e.g. "Products, Prices".</span>
            </div>
            <p className="muted small form-note">Saving writes a settings file for this
              connection, stores any key you typed in the private .env file, and runs the first
              check straight away.</p>
          </div>
        )}
        {error && <div className="banner-error" role="alert">{error}</div>}

        <div className="wizard-nav">
          {step > 0 && (
            <button type="button" className="btn btn-ghost" onClick={() => goTo(step - 1)}>
              <ArrowLeft size={16} aria-hidden /> Back
            </button>
          )}
          <span className="grow" />
          {!canNext && step < 2 && <span className="muted small">Test the connection to continue.</span>}
          {step < 3 ? (
            <button type="button" className="btn btn-primary" disabled={!canNext || busy !== null}
                    onClick={() => goTo(step + 1)}>
              Next <ArrowRight size={16} aria-hidden />
            </button>
          ) : (
            <button type="button" className="btn btn-primary" onClick={save}
                    disabled={busy !== null || !name.trim() || problems.length > 0}>
              {busy === "save" ? <Loader2 size={16} className="spin" aria-hidden /> : <Save size={16} aria-hidden />}
              {id ? "Save changes" : "Save and start checking"}
            </button>
          )}
        </div>
      </section>
    </div>
  );
}
