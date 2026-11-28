// Re-mounted when switching between Accounts and Agent Wallet: a short, clean fade under the fixed header.
export default function BankTemplate({ children }: { children: React.ReactNode }) {
  return <div className="animate-content-in">{children}</div>;
}
