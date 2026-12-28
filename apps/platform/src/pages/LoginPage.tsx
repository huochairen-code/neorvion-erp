import { ApiError } from '@neorvion/shared';
import { App, Button, Card, Form, Input, Typography } from 'antd';
import { useNavigate } from 'react-router-dom';
import { fetchIamProfile, loginAccount, logoutAccount } from '@/api/auth';
import { expireSession } from '@/api/client';
import { useAuthStore } from '@/stores/auth-store';

interface LoginFormValues {
  email: string;
  password: string;
}

export function LoginPage() {
  const navigate = useNavigate();
  const { message } = App.useApp();
  const markAuthenticated = useAuthStore((s) => s.markAuthenticated);

  const onFinish = async (values: LoginFormValues) => {
    try {
      const tokens = await loginAccount(values);
      markAuthenticated(tokens.access_token);
      const profile = await fetchIamProfile();
      if (profile.platform_role !== 'ADMIN' && profile.platform_role !== 'VIEWER') {
        await logoutAccount();
        expireSession();
        message.error('当前账号没有 Platform 权限。租户管理员不能进入本中台。');
        return;
      }
      navigate('/', { replace: true });
    } catch (error) {
      message.error(error instanceof ApiError ? error.message : '登录失败');
    }
  };

  return (
    <div className="flex min-h-full items-center justify-center p-6">
      <Card className="w-full max-w-md" title="Neorvion Platform">
        <Typography.Paragraph type="secondary">
          使用 IAM 平台身份登录。普通租户管理员无法进入。
        </Typography.Paragraph>
        <Form layout="vertical" className="nv-form-stack" onFinish={onFinish}>
          <Form.Item label="邮箱" name="email" rules={[{ required: true, type: 'email' }]}>
            <Input size="large" autoComplete="email" />
          </Form.Item>
          <Form.Item label="密码" name="password" rules={[{ required: true }]}>
            <Input.Password size="large" autoComplete="current-password" />
          </Form.Item>
          <Button type="primary" htmlType="submit" size="large" block>
            登录
          </Button>
        </Form>
      </Card>
    </div>
  );
}
