"use client";

import { Card, CardContent, CardHeader } from "@/components/ui/card";

/** Semantic skeleton placeholders rendered while analysis or reply reconciliation runs. */
export function WorkspaceSkeleton() {
  return (
    <div
      className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start skeleton"
      aria-busy="true"
      aria-hidden="true"
      inert
    >
      <div className="lg:col-span-5">
        <Card>
          <CardHeader>
            <div className="skeleton-bar h-4 w-44 rounded" />
            <div className="skeleton-bar h-5 w-24 rounded-full" />
          </CardHeader>
          <CardContent className="space-y-3">
            <div className="skeleton-bar h-3 w-full rounded" />
            <div className="skeleton-bar h-3 w-11/12 rounded" />
            <div className="skeleton-bar h-3 w-4/5 rounded" />
            <div className="skeleton-bar h-3 w-5/6 rounded" />
          </CardContent>
        </Card>
      </div>
      <div className="lg:col-span-7 space-y-5">
        <Card>
          <CardHeader>
            <div className="skeleton-bar h-4 w-36 rounded" />
            <div className="skeleton-bar h-5 w-20 rounded-full" />
          </CardHeader>
          <CardContent className="space-y-3">
            <div className="skeleton-bar h-14 w-full rounded-lg" />
            <div className="skeleton-bar h-14 w-full rounded-lg" />
            <div className="skeleton-bar h-14 w-full rounded-lg" />
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <div className="skeleton-bar h-4 w-48 rounded" />
          </CardHeader>
          <CardContent className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div className="skeleton-bar h-24 rounded-lg" />
            <div className="skeleton-bar h-24 rounded-lg" />
            <div className="skeleton-bar h-24 rounded-lg" />
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
