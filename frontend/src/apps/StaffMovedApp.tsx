import React from 'react';
import { AppShell } from '../components/layout/AppShell';
import { StaffMoved } from '../components/Shared/StaffMoved';

export default function StaffMovedApp() {
  return (
    <AppShell currentView="console" onViewChange={() => {}} navItems={[]} showDrawer={false} showBottomNav={false}>
      <StaffMoved />
    </AppShell>
  );
}
