import { useState } from 'react';
import { Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import { getSessionUser, logoutUser, updateEmail } from '../api/auth';
import { navigate, routes } from '../navigation/routes';

export default function ProfileScreen() {
  const user = getSessionUser();
  const [email, setEmail] = useState('');
  const [currentEmail, setCurrentEmail] = useState(user?.email ?? '');
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');
  const [busy, setBusy] = useState(false);

  async function saveEmail() {
    if (busy) {
      return;
    }
    setBusy(true);
    setError('');
    setStatus('');
    const result = await updateEmail(email);
    setBusy(false);
    if (!result.ok) {
      setError(result.error);
      return;
    }
    setCurrentEmail(result.user.email);
    setEmail('');
    setStatus('Почта изменена');
  }

  function logout() {
    logoutUser().finally(() => navigate(routes.login));
  }

  return (
    <View style={styles.screen}>
      <Text style={styles.title}>Профиль</Text>
      <Text style={styles.label}>текущая почта</Text>
      <Text testID="profile_email" style={styles.value}>{currentEmail || 'нет данных'}</Text>

      <Text style={styles.label}>новая почта</Text>
      <TextInput
        accessibilityLabel="Новая почта"
        testID="profile_new_email"
        value={email}
        onChangeText={setEmail}
        autoCapitalize="none"
        autoCorrect={false}
        keyboardType="email-address"
        maxLength={100}
        style={styles.input}
      />
      <Pressable testID="profile_save_email" onPress={saveEmail} style={styles.button}>
        <Text style={styles.buttonText}>{busy ? 'Сохранение…' : 'Сменить почту'}</Text>
      </Pressable>

      {error ? <Text testID="profile_error" style={styles.error}>{error}</Text> : null}
      {status ? <Text testID="profile_status" style={styles.status}>{status}</Text> : null}

      <Pressable testID="profile_logout" onPress={logout} style={styles.button}>
        <Text style={styles.buttonText}>Выйти</Text>
      </Pressable>
      <Pressable testID="profile_back" onPress={() => navigate(routes.home)} style={styles.back}>
        <Text style={styles.backText}>Назад</Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  screen: {
    flex: 1,
    backgroundColor: '#021601',
    paddingHorizontal: 24,
    paddingTop: 48,
    gap: 12,
  },
  title: {
    color: '#8BEA87',
    fontSize: 28,
    marginBottom: 8,
  },
  label: {
    color: '#8BEA87',
    fontSize: 16,
  },
  value: {
    color: '#E8FFE4',
    fontSize: 18,
  },
  input: {
    borderWidth: 1,
    borderColor: '#8BEA87',
    color: '#E8FFE4',
    fontSize: 18,
    paddingHorizontal: 12,
    paddingVertical: 10,
  },
  button: {
    borderWidth: 1,
    borderColor: '#8BEA87',
    paddingVertical: 12,
    alignItems: 'center',
  },
  buttonText: {
    color: '#8BEA87',
    fontSize: 18,
  },
  error: {
    color: '#FF5A4A',
    fontSize: 16,
  },
  status: {
    color: '#8BEA87',
    fontSize: 16,
  },
  back: {
    marginTop: 12,
    alignItems: 'center',
    paddingVertical: 8,
  },
  backText: {
    color: '#8BEA87',
    fontSize: 18,
  },
});
