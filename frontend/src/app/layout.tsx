import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Clinic Voice Receptionist — every patient call answered",
  description:
    "An AI receptionist for small clinics in India. It answers every patient call, books and reschedules appointments, answers clinic questions and sends reminders — 24×7.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className="antialiased">{children}</body>
    </html>
  );
}
