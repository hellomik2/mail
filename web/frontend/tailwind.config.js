/** @type {import('tailwindcss').Config} */
export default {
  content: ['./src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        fern: {
          50: '#f0faf5',
          100: '#dcf1e3',
          200: '#bde0c7',
          300: '#9dd0a9',
          400: '#6eb887',
          500: '#1d7347',
          600: '#18623c',
          700: '#145131',
          800: '#104027',
          900: '#0c301d',
          950: '#081f13',
        },
      },
      fontFamily: {
        sans: ['"Pretendard"', '"Malgun Gothic"', '"Apple SD Gothic Neo"', 'sans-serif'],
      },
      borderRadius: {
        '4': '4px',
      },
    },
  },
  plugins: [],
}
