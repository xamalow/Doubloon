// Re-mounted when switching between Sales, Pricing policy and Earnings: a short, clean fade of the content only.
export default function DoubloonTemplate({ children }: { children: React.ReactNode }) {
  return <div className="animate-content-in">{children}</div>;
}
