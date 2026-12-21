import { useRef, useState } from 'react';
import { Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import { loginUser } from '../api/auth';
import AuthLayout, {
  fieldFilled,
  LOAD_MS,
  loadRatio,
  useAuthFont,
  wait,
} from '../components/auth/AuthLayout';
import { navigate, routes } from '../navigation/routes';

const STEPS = 2;

export default function LoginScreen() {
  const font = useAuthFont();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [finishing, setFinishing] = useState(false);
  const submitting = useRef(false);
  const filled = Number(fieldFilled(email)) + Number(fieldFilled(password));

  async function submit() {
    if (submitting.current) {
      return;
    }
    submitting.current = true;
    setFinishing(true);
    setError('');
    try {
      await wait(LOAD_MS);
      const result = await loginUser({ email, password });
      if (!result.ok) {
        setError(result.error);
        setFinishing(false);
        return;
      }
      navigate(routes.home);
    } finally {
      submitting.current = false;
    }
  }

  return (
    <AuthLayout progress={loadRatio(filled, STEPS, finishing)} font={font}>
      <View style={styles.field}>
        <Text style={[styles.label, font]}>email</Text>
        <TextInput
          accessibilityLabel="Email"
          testID="login_email"
          value={email}
          onChangeText={setEmail}
          autoCapitalize="none"
          autoCorrect={false}
          keyboardType="email-address"
          maxLength={100}
          style={[styles.input, font]}
        />
      </View>

      <View style={styles.field}>
        <View style={styles.passwordRow}>
          <Text style={[styles.label, font]}>пароль</Text>
          <Pressable
            accessibilityRole="button"
            testID="login_forgot"
            onPress={() => navigate(routes.passwordReset)}
          >
            <Text style={[styles.forgot, font]}>забыли пароль?</Text>
          </Pressable>
        </View>
        <TextInput
          accessibilityLabel="Пароль"
          testID="login_password"
          value={password}
          onChangeText={setPassword}
          secureTextEntry
          maxLength={72}
          style={[styles.input, font]}
        />
      </View>

      {error ? <Text testID="login_error" style={[styles.error, font]}>{error}</Text> : null}

      <Pressable
        accessibilityRole="button"
        testID="login_submit"
        onPress={submit}
        style={({ pressed, hovered }) => [
          styles.button,
          (pressed || hovered) && styles.buttonHot,
        ]}
      >
        {({ pressed, hovered }) => (
          <Text style={[styles.buttonText, font, (pressed || hovered) && styles.buttonTextHot]}>
            ВОЙТИ
          </Text>
        )}
      </Pressable>

      <Pressable
        accessibilityRole="button"
        testID="login_go_register"
        onPress={() => navigate(routes.register)}
        style={styles.link}
      >
        <Text style={[styles.linkText, font]}>[создать аккаунт]</Text>
      </Pressable>
    </AuthLayout>
  );
}

const styles = StyleSheet.create({
  field: {
    gap: 2,
  },
  label: {
    color: '#61FF49',
    fontSize: 18,
    lineHeight: 20,
  },
  input: {
    height: 42,
    backgroundColor: '#1f9a22',
    color: '#efffe8',
    fontSize: 18,
    paddingHorizontal: 10,
  },
  passwordRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  forgot: {
    color: '#61FF49',
    fontSize: 16,
  },
  error: {
    color: '#ff5a4a',
    fontSize: 16,
  },
  button: {
    alignSelf: 'center',
    marginTop: 18,
    minWidth: 210,
    borderWidth: 3,
    borderColor: '#7CFF6B',
    backgroundColor: '#0c5c12',
    paddingVertical: 14,
    paddingHorizontal: 28,
    alignItems: 'center',
  },
  buttonHot: {
    backgroundColor: '#8dff7a',
  },
  buttonText: {
    color: '#7CFF6B',
    fontSize: 28,
  },
  buttonTextHot: {
    color: '#062006',
  },
  link: {
    alignItems: 'center',
    marginTop: 8,
  },
  linkText: {
    color: '#7CFF6B',
    fontSize: 16,
  },
});
