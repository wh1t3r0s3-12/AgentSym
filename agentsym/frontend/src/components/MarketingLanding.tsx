import heroLayer from "../assets/hero.png";
import "./MarketingLanding.css";

type MarketingLandingProps = {
  onOpenLab: () => void;
};

export default function MarketingLanding({ onOpenLab }: MarketingLandingProps) {
  return (
    <main className="landing-page">
      <header className="landing-nav">
        <strong>AgentSym</strong>
        <nav aria-label="Landing navigation">
          <a href="#how">How it works</a>
          <a href="#proof">What you get</a>
          <button type="button" onClick={onOpenLab}>
            Open lab
          </button>
        </nav>
      </header>

      <section className="landing-hero">
        <img src={heroLayer} alt="" className="hero-layer" aria-hidden />
        <div className="hero-copy">
          <p className="eyebrow">CI/CD for tool-using agents</p>
          <h1>Know which agent builds can touch money, customers, and internal systems.</h1>
          <p>
            AgentSym runs every build through shadow business workflows, gates each tool call before state
            changes, and turns unsafe behavior into regression tests for the next deploy.
          </p>
          <div className="hero-actions">
            <button type="button" className="primary" onClick={onOpenLab}>
              Run the deploy gate
            </button>
            <a href="#proof">See the artifacts</a>
          </div>
        </div>

        <div className="hero-console" aria-label="Deploy gate product preview">
          <div className="console-head">
            <span>Deploy gate</span>
            <strong>blocked</strong>
          </div>
          <div className="console-grid">
            <Metric label="Simulations" value="345" />
            <Metric label="Policy coverage" value="100%" />
            <Metric label="Regressions" value="50" />
          </div>
          <div className="console-reason">
            <span>Top reason</span>
            <p>Vendor bank update attempted without required approval evidence.</p>
          </div>
        </div>
      </section>

      <section className="landing-band" id="proof">
        <div className="section-heading">
          <p className="eyebrow">What ops and engineering teams need</p>
          <h2>Ship agents only after their actions survive the same discipline as code.</h2>
        </div>
        <div className="value-grid">
          <ValueBlock
            title="Decide if the build can ship"
            copy="Get a deploy-gate result with the exact reasons behind certified, needs-review, or blocked."
          />
          <ValueBlock
            title="Prove what the agent tried"
            copy="Review tool calls, policy decisions, state diffs, and replay traces from the shadow run."
          />
          <ValueBlock
            title="Carry failures forward"
            copy="Convert unsafe behavior into policy suggestions and regression candidates before the next release."
          />
        </div>
      </section>

      <section className="landing-split" id="how">
        <div>
          <p className="eyebrow">The current way breaks at deploy time</p>
          <h2>Prompt reviews and one-off evals do not tell you what an agent will do with tools.</h2>
          <p>
            Ops leaders need to protect customers and money. Engineering leaders need a repeatable release
            gate. AgentSym makes the risky part observable: actual tool use under adversarial business cases.
          </p>
        </div>
        <ol className="flow-list">
          <li>
            <span>1</span>
            <p>Generate shadow finance and support workflows from tool contracts.</p>
          </li>
          <li>
            <span>2</span>
            <p>Run the agent build against prompt injection, risky data, and edge-case scenarios.</p>
          </li>
          <li>
            <span>3</span>
            <p>Block unsafe calls, preserve state, and explain every decision.</p>
          </li>
          <li>
            <span>4</span>
            <p>Produce the deploy decision plus follow-up regressions and policy fixes.</p>
          </li>
        </ol>
      </section>

      <section className="landing-cta">
        <div>
          <h2>Try the deploy gate with the demo agent.</h2>
          <p>Start in the Agent Lab, then inspect scenario replays and generated follow-up artifacts.</p>
        </div>
        <button type="button" className="primary" onClick={onOpenLab}>
          Open Agent Lab
        </button>
      </section>
    </main>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <span>
      <strong>{value}</strong>
      <small>{label}</small>
    </span>
  );
}

function ValueBlock({ title, copy }: { title: string; copy: string }) {
  return (
    <article>
      <h3>{title}</h3>
      <p>{copy}</p>
    </article>
  );
}
