import { useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import { confirmPasswordReset, requestPasswordReset } from '../api/auth';
import { navigate, routes } from '../navigation/routes';

export default function PasswordResetScreen() {
  const [step, setStep] = useState('email');
  const [email, setEmail] = useState('');
  const [token, setToken] = useState('');
  const [password, setPassword] = useState('');
  const [repeat, setRepeat] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function sendEmail() {
    if (busy) {
      return;
    }
    setBusy(true);
    setError('');
    const result = await requestPasswordReset(email);
    setBusy(false);
    if (!result.ok) {
      setError(result.error);
      return;
    }
    setStep('sent');
  }

  async function savePassword() {
    if (busy) {
      return;
    }
    setBusy(true);
    setError('');
    const result = await confirmPasswordReset({ token, password, repeat });
    setBusy(false);
    if (!result.ok) {
      setError(result.error);
      return;
    }
    navigate(routes.login);
  }

  function goBack() {
    setError('');
    if (step === 'password') {
      setStep('sent');
      return;
    }
    if (step === 'sent') {
      setStep('email');
      return;
    }
    navigate(routes.login);
  }

  return (
    <ScrollView contentContainerStyle={styles.screen} keyboardShouldPersistTaps="handled">
      <Pressable testID="reset_back" onPress={goBack} style={styles.button}>
        <Text>назад</Text>
      </Pressable>
      <Text style={styles.title}>Сброс пароля</Text>

      {step === 'email' ? (
        <View style={styles.block}>
          <Text>email</Text>
          <TextInput
            accessibilityLabel="Email"
            testID="reset_email"
            value={email}
            onChangeText={setEmail}
            autoCapitalize="none"
            autoCorrect={false}
            keyboardType="email-address"
            maxLength={100}
            style={styles.input}
          />
          <Pressable testID="reset_send" onPress={sendEmail} style={styles.button}>
            <Text>{busy ? 'отправка...' : 'отправить письмо'}</Text>
          </Pressable>
        </View>
      ) : null}

      {step === 'sent' ? (
        <View style={styles.block}>
          <Text>Письмо отправлено. Откройте почту, скопируйте токен и вернитесь в приложение.</Text>
          <Pressable
            testID="reset_received"
            onPress={() => {
              setError('');
              setStep('password');
            }}
            style={styles.button}
          >
            <Text>письмо получил</Text>
          </Pressable>
        </View>
      ) : null}

      {step === 'password' ? (
        <View style={styles.block}>
          <Text>токен из письма</Text>
          <TextInput
            accessibilityLabel="Токен"
            testID="reset_token"
            value={token}
            onChangeText={setToken}
            autoCapitalize="none"
            autoCorrect={false}
            maxLength={255}
            style={styles.input}
          />
          <Text>новый пароль</Text>
          <TextInput
            accessibilityLabel="Новый пароль"
            testID="reset_password"
            value={password}
            onChangeText={setPassword}
            secureTextEntry
            maxLength={72}
            style={styles.input}
          />
          <Text>повторите пароль</Text>
          <TextInput
            accessibilityLabel="Повтор пароля"
            testID="reset_repeat"
            value={repeat}
            onChangeText={setRepeat}
            secureTextEntry
            maxLength={72}
            style={styles.input}
          />
          <Pressable testID="reset_confirm" onPress={savePassword} style={styles.button}>
            <Text>{busy ? 'сохранение...' : 'подтвердить'}</Text>
          </Pressable>
        </View>
      ) : null}

      {error ? <Text testID="reset_error" style={styles.error}>{error}</Text> : null}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  screen: {
    padding: 24,
    gap: 16,
  },
  title: {
    fontSize: 22,
  },
  block: {
    gap: 8,
  },
  input: {
    borderWidth: 1,
    borderColor: '#000000',
    paddingHorizontal: 8,
    paddingVertical: 8,
    fontSize: 16,
  },
  button: {
    borderWidth: 1,
    borderColor: '#000000',
    paddingVertical: 10,
    paddingHorizontal: 12,
    alignSelf: 'flex-start',
  },
  error: {
    color: '#aa0000',
  },
});
