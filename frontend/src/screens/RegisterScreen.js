import { useRef, useState } from 'react';
import { Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import { registerUser } from '../api/auth';
import AuthLayout, {
  fieldFilled,
  LOAD_MS,
  loadRatio,
  useAuthFont,
  wait,
} from '../components/auth/AuthLayout';
import { navigate, routes } from '../navigation/routes';

const STEPS = 3;

export default function RegisterScreen() {
  const font = useAuthFont();
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [finishing, setFinishing] = useState(false);
  const submitting = useRef(false);
  const filled = Number(fieldFilled(name)) + Number(fieldFilled(email)) + Number(fieldFilled(password));

  async function submit() {
    if (submitting.current) {
      return;
    }
    submitting.current = true;
    setFinishing(true);
    setError('');
    try {
      await wait(LOAD_MS);
      const result = await registerUser({ email, password, name });
      if (!result.ok) {
        setError(result.error);
        setFinishing(false);
        return;
      }
      navigate(routes.login);
    } finally {
      submitting.current = false;
    }
  }

  return (
    <AuthLayout progress={loadRatio(filled, STEPS, finishing)} font={font}>
      <View style={styles.field}>
        <Text style={[styles.label, font]}>имя</Text>
        <TextInput
          accessibilityLabel="Имя"
          testID="register_name"
          value={name}
          onChangeText={setName}
          maxLength={45}
          style={[styles.input, font]}
        />
      </View>

      <View style={styles.field}>
        <Text style={[styles.label, font]}>email</Text>
        <TextInput
          accessibilityLabel="Email"
          testID="register_email"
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
        <Text style={[styles.label, font]}>пароль</Text>
        <TextInput
          accessibilityLabel="Пароль"
          testID="register_password"
          value={password}
          onChangeText={setPassword}
          secureTextEntry
          maxLength={72}
          style={[styles.input, font]}
        />
      </View>

      {error ? <Text testID="register_error" style={[styles.error, font]}>{error}</Text> : null}

      <Pressable
        accessibilityRole="button"
        testID="register_submit"
        onPress={submit}
        style={({ pressed, hovered }) => [
          styles.button,
          (pressed || hovered) && styles.buttonHot,
        ]}
      >
        {({ pressed, hovered }) => (
          <Text style={[styles.buttonText, font, (pressed || hovered) && styles.buttonTextHot]}>
            СОЗДАТЬ{'\n'}АККАУНТ
          </Text>
        )}
      </Pressable>

      <Pressable
        accessibilityRole="button"
        testID="register_go_login"
        onPress={() => navigate(routes.login)}
        style={styles.link}
      >
        <Text style={[styles.linkText, font]}>[у меня уже есть аккаунт]</Text>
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
  error: {
    color: '#ff5a4a',
    fontSize: 16,
  },
  button: {
    alignSelf: 'center',
    marginTop: 12,
    minWidth: 220,
    borderWidth: 3,
    borderColor: '#7CFF6B',
    backgroundColor: '#0c5c12',
    paddingVertical: 12,
    paddingHorizontal: 22,
    alignItems: 'center',
  },
  buttonHot: {
    backgroundColor: '#8dff7a',
    borderColor: '#062006',
  },
  buttonText: {
    color: '#7CFF6B',
    fontSize: 26,
    textAlign: 'center',
    lineHeight: 30,
  },
  buttonTextHot: {
    color: '#062006',
  },
  link: {
    alignItems: 'center',
  },
  linkText: {
    color: '#7CFF6B',
    fontSize: 16,
  },
});
