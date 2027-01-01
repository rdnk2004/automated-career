import { Link } from 'react-router-dom';
import { ArrowUpRight, Award, FileText, Github, Linkedin } from 'lucide-react';
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/card';

const dimensions = {
  linkedin: { title: 'LinkedIn profile', icon: Linkedin, href: '/linkedin', link: 'Review profile', color: '#60a5fa' },
  github: { title: 'GitHub portfolio', icon: Github, href: '/github', link: 'Review projects', color: '#c084fc' },
  resume: { title: 'Resume fit', icon: FileText, href: '/resume', link: 'Review resume', color: '#34d399' },
  overall: { title: 'Overall fit', icon: Award, href: null, link: null, color: '#818cf8' },
};

interface CareerScoreCardProps {
  dimension: keyof typeof dimensions;
  score: number;
}

export function CareerScoreCard({ dimension, score }: CareerScoreCardProps) {
  const { title, icon: Icon, href, link, color } = dimensions[dimension];
  return (
    <Card className="glass-card border-border/50">
      <CardHeader className="pb-2">
        <CardTitle className="text-xs font-semibold uppercase tracking-wider text-muted-foreground flex items-center gap-2">
          <Icon color={color} className="h-4 w-4" aria-hidden />
          {title}
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4 pt-1">
        <div className="flex items-center justify-between">
          <div>
            <div className="text-3xl font-extrabold font-heading tracking-tight text-foreground">
              {score} <span className="text-xs font-semibold text-muted-foreground font-sans">/ 100</span>
            </div>
            <span className="text-[11px] text-muted-foreground">AI estimate</span>
          </div>
          <svg viewBox="0 0 64 64" className="h-14 w-14 -rotate-90" fill="none" strokeWidth="5" aria-hidden>
            <circle cx="32" cy="32" r="28" className="stroke-secondary/70" />
            <circle cx="32" cy="32" r="28" stroke={color} pathLength="100"
              strokeDasharray="100" strokeDashoffset={100 - score} strokeLinecap="round" />
          </svg>
        </div>
        {href && (
          <Link to={href} className="flex items-center justify-between p-2 rounded-xl bg-secondary/40 hover:bg-secondary/80 border border-border/30 text-xs font-medium">
            {link}
            <ArrowUpRight className="h-3.5 w-3.5" aria-hidden />
          </Link>
        )}
      </CardContent>
    </Card>
  );
}
