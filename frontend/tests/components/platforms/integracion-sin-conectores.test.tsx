/** DIS-169: Plataformas ya no ofrece configurar conectores desde la web. */
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { PlatformIntegrationFields } from '@/components/platforms/platform-integration-fields';

afterEach(cleanup);

describe('Integración «conector» en el formulario de plataforma', () => {
  it('no muestra el acceso a la pantalla de conectores y avisa que se configuran en el código', () => {
    const { container } = render(
      <PlatformIntegrationFields
        value={{ integration_type: 'conector', ldap_group_user_dn: '', ldap_group_admin_dn: '' }}
        onChange={() => {}}
        isSuperadmin
        isEdit={false}
        errors={{}}
      />,
    );
    expect(screen.queryByRole('link', { name: /configurar conectores/i })).toBeNull();
    expect(container.querySelector('a[href="/admin/connectors"]')).toBeNull();
    expect(screen.getByText(/conectores\.yaml/)).toBeTruthy();
  });
});
