import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "HepVar — Hepatology Variant Intelligence",
  description: "Collects, scores and explains public evidence on variants in liver genes.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="paper min-h-screen antialiased">{children}</body>
    </html>
  );
}
