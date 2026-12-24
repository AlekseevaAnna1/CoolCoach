import { useEffect, useState } from 'react';
import {
  Image,
  ImageBackground,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
  useWindowDimensions,
} from 'react-native';
import { useFonts } from 'expo-font';
import Svg, { Text as SvgText } from 'react-native-svg';
import { confirmPasswordReset, requestPasswordReset } from '../api/auth';
import { navigate, routes } from '../navigation/routes';

const background = require('../../assets/home/background.png');
const header = require('../../assets/reset/header.png');
const mailPlaque = require('../../assets/reset/mail-sent.png');

const SHADOW = 6;
const MAIL_LINES = [
  'Письмо',
  'отправлено.',
  'Откройте почту,',
  'скопируйте токен',
  'и вернитесь в',
  'приложение',
];

function ShadowPlaque({ children, style, plaqueStyle, radius }) {
  return (
    <View style={[styles.shadowHost, style]}>
      <View style={[styles.shadowBlock, radius ? { borderRadius: radius } : null]} />
      <View style={plaqueStyle}>{children}</View>
    </View>
  );
}

function MailText({ fontsLoaded }) {
  const lineHeight = 22;
  const height = MAIL_LINES.length * lineHeight + 6;
  return (
    <Svg width="100%" height={height}>
      {MAIL_LINES.map((line, index) => (
        <SvgText
          key={line}
          x="50%"
          y={16 + index * lineHeight}
          fill="#014B13"
          stroke="#098B1C"
          strokeWidth={0.7}
          fontFamily={fontsLoaded ? 'OCRBecker' : undefined}
          fontSize={17}
          fontWeight="normal"
          textAnchor="middle"
        >
          {line}
        </SvgText>
      ))}
    </Svg>
  );
}

function ActionLabel({ children, fontsLoaded, width }) {
  const fontSize = Math.min(42, Math.floor((width - 16) * 42 / 268));
  return (
    <Svg width={width} height={58}>
      <SvgText
        x={width / 2}
        y={42}
        fill="#000000"
        fontFamily={fontsLoaded ? 'Monolisk' : undefined}
        fontSize={fontSize}
        letterSpacing={1}
        textAnchor="middle"
      >
        {children}
      </SvgText>
    </Svg>
  );
}

export default function PasswordResetScreen() {
  const { width } = useWindowDimensions();
  const [fontsLoaded] = useFonts({
    OCRBecker: require('../../assets/fonts/OCRBecker.otf'),
    Monolisk: require('../../assets/fonts/Monolisk-Black.ttf'),
  });
  const ocr = fontsLoaded ? styles.ocr : null;

  const [step, setStep] = useState('email');
  const [email, setEmail] = useState('');
  const [token, setToken] = useState('');
  const [password, setPassword] = useState('');
  const [repeat, setRepeat] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [dots, setDots] = useState(0);

  useEffect(() => {
    if (!busy || step !== 'password') {
      setDots(0);
      return undefined;
    }
    const timer = setInterval(() => {
      setDots((current) => (current + 1) % 4);
    }, 400);
    return () => clearInterval(timer);
  }, [busy, step]);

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
    <ImageBackground source={background} resizeMode="cover" style={styles.screen}>
      <ScrollView contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled">
        <Image
          source={header}
          resizeMode="stretch"
          style={[styles.header, { width, height: Math.round(width * 314 / 1080) }]}
        />

        {step === 'email' ? (
          <View style={styles.block}>
            <Text style={[styles.label, ocr]}>напишите свой email</Text>
            <ShadowPlaque plaqueStyle={styles.inputPlaque}>
              <TextInput
                accessibilityLabel="Email"
                testID="reset_email"
                value={email}
                onChangeText={setEmail}
                autoCapitalize="none"
                autoCorrect={false}
                keyboardType="email-address"
                maxLength={100}
                style={[styles.input, ocr]}
              />
            </ShadowPlaque>
            <Pressable
              testID="reset_send"
              onPress={sendEmail}
              style={styles.actionHost}
            >
              {({ pressed, hovered }) => (
                <ShadowPlaque
                  radius={8}
                  style={{ width: width - 40 }}
                  plaqueStyle={[styles.action, (pressed || hovered) && styles.actionHot]}
                >
                  <ActionLabel fontsLoaded={fontsLoaded} width={width - 64}>Отправить письмо</ActionLabel>
                </ShadowPlaque>
              )}
            </Pressable>
          </View>
        ) : null}

        {step === 'sent' ? (
          <View style={styles.sentBlock}>
            <ShadowPlaque style={styles.mailHost} plaqueStyle={styles.mailPlaque}>
              <ImageBackground source={mailPlaque} resizeMode="stretch" style={styles.mailArt}>
                <MailText fontsLoaded={fontsLoaded} />
              </ImageBackground>
            </ShadowPlaque>
            <Pressable
              testID="reset_received"
              onPress={() => {
                setError('');
                setStep('password');
              }}
              style={[styles.receivedHost, { width: width - 16 }]}
            >
              <Text
                numberOfLines={1}
                adjustsFontSizeToFit
                minimumFontScale={0.8}
                style={[styles.received, ocr]}
              >
                [письмо получено]
              </Text>
            </Pressable>
          </View>
        ) : null}

        {step === 'password' ? (
          <View style={styles.block}>
            <Text style={[styles.label, ocr]}>токен</Text>
            <ShadowPlaque plaqueStyle={styles.inputPlaque}>
              <TextInput
                accessibilityLabel="Токен"
                testID="reset_token"
                value={token}
                onChangeText={setToken}
                autoCapitalize="none"
                autoCorrect={false}
                maxLength={255}
                style={[styles.input, ocr]}
              />
            </ShadowPlaque>
            <Text style={[styles.label, ocr]}>новый пароль</Text>
            <ShadowPlaque plaqueStyle={styles.inputPlaque}>
              <TextInput
                accessibilityLabel="Новый пароль"
                testID="reset_password"
                value={password}
                onChangeText={setPassword}
                secureTextEntry
                maxLength={72}
                style={[styles.input, ocr]}
              />
            </ShadowPlaque>
            <Text style={[styles.label, ocr]}>повторите пароль</Text>
            <ShadowPlaque plaqueStyle={styles.inputPlaque}>
              <TextInput
                accessibilityLabel="Повтор пароля"
                testID="reset_repeat"
                value={repeat}
                onChangeText={setRepeat}
                secureTextEntry
                maxLength={72}
                style={[styles.input, ocr]}
              />
            </ShadowPlaque>
            <Pressable
              testID="reset_confirm"
              onPress={savePassword}
              style={styles.actionHost}
            >
              {({ pressed, hovered }) => (
                <ShadowPlaque
                  radius={8}
                  style={{ width: width - 40 }}
                  plaqueStyle={[styles.action, (pressed || hovered) && styles.actionHot]}
                >
                  <ActionLabel fontsLoaded={fontsLoaded} width={width - 64}>Подтвердить</ActionLabel>
                </ShadowPlaque>
              )}
            </Pressable>
            {busy ? (
              <Text style={[styles.confirming, ocr]}>{`подтверждение${'.'.repeat(dots)}`}</Text>
            ) : null}
          </View>
        ) : null}

        {error ? <Text testID="reset_error" style={[styles.error, ocr]}>{error}</Text> : null}

        <Pressable testID="reset_back" onPress={goBack} style={styles.back}>
          <Text style={[styles.backText, ocr]}>[НАЗАД]</Text>
        </Pressable>
      </ScrollView>
    </ImageBackground>
  );
}

const styles = StyleSheet.create({
  screen: {
    flex: 1,
    backgroundColor: '#021601',
  },
  content: {
    paddingBottom: 36,
    alignItems: 'center',
  },
  header: {
    alignSelf: 'stretch',
    marginBottom: 28,
  },
  block: {
    width: '100%',
    paddingHorizontal: 28,
    gap: 2,
  },
  sentBlock: {
    width: '100%',
    paddingHorizontal: 36,
    alignItems: 'center',
    gap: 16,
    marginTop: 24,
  },
  label: {
    color: '#61FF49',
    fontSize: 18,
    lineHeight: 20,
    marginTop: 10,
    marginBottom: 2,
  },
  shadowHost: {
    marginRight: SHADOW,
    marginBottom: SHADOW,
  },
  shadowBlock: {
    position: 'absolute',
    left: SHADOW,
    top: SHADOW,
    right: -SHADOW,
    bottom: -SHADOW,
    backgroundColor: '#000000',
  },
  inputPlaque: {
    backgroundColor: '#1F8015',
    minHeight: 54,
    justifyContent: 'center',
  },
  input: {
    color: '#E8FFE4',
    fontSize: 22,
    paddingHorizontal: 12,
    paddingVertical: 10,
  },
  actionHost: {
    alignSelf: 'center',
    marginTop: 18,
  },
  action: {
    width: '100%',
    minHeight: 68,
    backgroundColor: '#74FF7B',
    borderRadius: 8,
    paddingVertical: 12,
    paddingHorizontal: 12,
    alignItems: 'center',
    justifyContent: 'center',
  },
  actionHot: {
    backgroundColor: '#29FF33',
  },
  mailHost: {
    width: '100%',
  },
  mailPlaque: {
    width: '100%',
    aspectRatio: 902 / 620,
    overflow: 'hidden',
  },
  mailArt: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 16,
  },
  receivedHost: {
    alignItems: 'center',
  },
  received: {
    width: '100%',
    color: '#61FF49',
    fontSize: 26,
    textAlign: 'center',
  },
  confirming: {
    color: '#61FF49',
    fontSize: 24,
    textAlign: 'center',
    marginTop: 4,
  },
  error: {
    color: '#FF5A4A',
    fontSize: 18,
    textAlign: 'center',
    marginTop: 16,
    paddingHorizontal: 24,
  },
  back: {
    alignItems: 'center',
    marginTop: 52,
    paddingVertical: 8,
  },
  backText: {
    color: '#7CFF6B',
    fontSize: 24,
    textAlign: 'center',
  },
  ocr: {
    fontFamily: 'OCRBecker',
  },
});
