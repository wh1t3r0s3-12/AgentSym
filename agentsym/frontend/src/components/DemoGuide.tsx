type DemoGuideProps = {
  onOpenScenarioRuns?: () => void;
  onOpenControlRoom?: () => void;
  buildId?: string;
};

export default function DemoGuide({
  onOpenScenarioRuns,
  onOpenControlRoom,
  buildId,
}: DemoGuideProps) {
  return (
    <section className="lab-panel demo-guide" aria-label="Guided demo flow">
      <h2>5-minute judge script</h2>
      <p className="panel-copy">
        Policy gateway hardens; agent harness is crash-test scripted by default — not LLM retraining.
      </p>
      <ol className="demo-guide-steps">
        <li>
          <strong>Run Agent Lab</strong> — Standard preset. Watch difficulty (purple) rise while hard-variant
          pass rate (green) climbs.
        </li>
        <li>
          <strong>Expand loop trace</strong> — Policy document entries show learned blocks per trap tool.
        </li>
        <li>
          <strong>Inspect a failed run</strong>
          {onOpenScenarioRuns ? (
            <>
              {" — "}
              <button type="button" className="linkish" onClick={onOpenScenarioRuns}>
                Open Scenario Runs
              </button>
            </>
          ) : (
            " — use Scenario Runs tab"
          )}
          . Scorecard shows must_block / contract checks.
        </li>
        <li>
          <strong>Deploy gate</strong>
          {onOpenControlRoom ? (
            <>
              {" — "}
              <button type="button" className="linkish" onClick={onOpenControlRoom}>
                Control Room
              </button>
            </>
          ) : (
            " — Control Room tab"
          )}
          {buildId ? ` for build ${buildId}` : ""}. Download certification when gate passes review.
        </li>
      </ol>
    </section>
  );
}
