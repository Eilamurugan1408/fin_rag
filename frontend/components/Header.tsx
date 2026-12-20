export function Header() {
  return (
    <div
      className="flex items-center rounded-2xl border border-[rgba(99,102,241,0.2)] px-8 py-6 mb-6"
      style={{
        background:
          "linear-gradient(135deg, rgba(99,102,241,0.15) 0%, rgba(168,85,247,0.15) 100%)",
        backdropFilter: "blur(10px)",
      }}
    >
      <div className="flex flex-col">
        <div className="flex items-center gap-2">
          <span className="gradient-text text-3xl font-bold font-[family-name:var(--font-outfit)]">
            FinSight AI
          </span>
          <span className="bg-indigo-600 text-white text-xs font-semibold px-2.5 py-0.5 rounded-full uppercase tracking-wide">
            RAG Engine
          </span>
        </div>
        <div className="text-[var(--muted)] text-sm mt-1">
          Retrieval-Augmented Financial Intelligence Engine • Grounded Multi-Turn Analysis
        </div>
      </div>
    </div>
  );
}
