// Re-mounted on every navigation: each page slides in softly.
export default function Template({ children }: { children: React.ReactNode }) {
  return <div className="animate-page-in">{children}</div>;
}
