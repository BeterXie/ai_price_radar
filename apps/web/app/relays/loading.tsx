export default function RelaysLoading() {
  return (
    <div role="region" aria-label="正在加载中转站目录" className="shell py-12" aria-busy="true">
      <p role="status" className="text-sm text-[color:var(--muted)]">
        正在加载 API 中转站目录…
      </p>
    </div>
  );
}
