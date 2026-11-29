import styled from 'styled-components';
import { AuthCard, AuthFormSection } from './AuthCard';

const Title = styled.h1`
  font-family: ${({ theme }) => theme.fonts.sans};
  font-size: 22px;
  font-weight: 600;
  color: ${({ theme }) => theme.colors.text.primary};
  text-align: center;
  margin: 0;
`;

const Message = styled.p`
  font-family: ${({ theme }) => theme.fonts.sans};
  font-size: 14px;
  color: ${({ theme }) => theme.colors.text.secondary};
  text-align: center;
  margin: 0;
`;

const PrimaryButton = styled.button`
  width: 100%;
  padding: 12px 24px;
  font-family: ${({ theme }) => theme.fonts.sans};
  font-size: 15px;
  font-weight: 500;
  color: white;
  background: ${({ theme }) => theme.colors.accent.main};
  border: none;
  border-radius: ${({ theme }) => theme.radii.md};
  cursor: pointer;
  transition: all ${({ theme }) => theme.transitions.fast};

  &:hover {
    background: ${({ theme }) => theme.colors.accent.hover};
  }
`;

const SecondaryButton = styled.button`
  width: 100%;
  padding: 12px 24px;
  font-family: ${({ theme }) => theme.fonts.sans};
  font-size: 15px;
  font-weight: 500;
  color: ${({ theme }) => theme.colors.text.primary};
  background: ${({ theme }) => theme.colors.bg.surface};
  border: 1px solid ${({ theme }) => theme.colors.border.subtle};
  border-radius: ${({ theme }) => theme.radii.md};
  cursor: pointer;
  transition: all ${({ theme }) => theme.transitions.fast};

  &:hover {
    background: ${({ theme }) => theme.colors.bg.surfaceHover};
  }
`;

interface PermissionDeniedPageProps {
  onBack: () => void;
  onSignOut: () => void;
}

/** Shown on a 403: signed in, but denied access to the resource. */
export function PermissionDeniedPage({
  onBack,
  onSignOut,
}: PermissionDeniedPageProps) {
  return (
    <AuthCard showHeading={false}>
      <AuthFormSection role="alert">
        <Title>Permission denied</Title>
        <Message>
          You don&apos;t have access to this. Ask your production tracking
          administrator if you think you should.
        </Message>
        <PrimaryButton type="button" onClick={onBack}>
          Choose another project
        </PrimaryButton>
        <SecondaryButton type="button" onClick={onSignOut}>
          Sign out
        </SecondaryButton>
      </AuthFormSection>
    </AuthCard>
  );
}
