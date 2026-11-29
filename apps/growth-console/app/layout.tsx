import type { Metadata } from 'next';
import './globals.css';
export const metadata: Metadata = {title: 'Growth OS', description: 'Enterprise AI growth and customer experience platform: five domains, coordinated intelligence, governed execution'};
export default function RootLayout({children}: Readonly<{children: React.ReactNode}>) {
  return <html lang="en"><body>{children}</body></html>;
}
