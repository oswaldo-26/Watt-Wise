const weatherButton=document.getElementById('weatherButton');
const weatherStatus=document.getElementById('weatherStatus');
const weatherResult=document.getElementById('weatherResult');

if(weatherButton&&weatherStatus&&weatherResult){
  const weatherFields={
    icon:document.getElementById('weatherIcon'),
    condition:document.getElementById('weatherCondition'),
    temperature:document.getElementById('weatherTemperature'),
    feelsLike:document.getElementById('weatherFeelsLike'),
    humidity:document.getElementById('weatherHumidity'),
    low:document.getElementById('weatherLow'),
    high:document.getElementById('weatherHigh'),
    insight:document.getElementById('weatherInsight')
  };
  const weatherDescriptions={
    0:'Clear sky',
    1:'Mainly clear',
    2:'Partly cloudy',
    3:'Overcast',
    45:'Fog',
    48:'Depositing rime fog',
    51:'Light drizzle',
    53:'Moderate drizzle',
    55:'Dense drizzle',
    56:'Freezing drizzle',
    57:'Dense freezing drizzle',
    61:'Light rain',
    63:'Moderate rain',
    65:'Heavy rain',
    66:'Freezing rain',
    67:'Heavy freezing rain',
    71:'Light snow',
    73:'Moderate snow',
    75:'Heavy snow',
    77:'Snow grains',
    80:'Light rain showers',
    81:'Moderate rain showers',
    82:'Violent rain showers',
    85:'Light snow showers',
    86:'Heavy snow showers',
    95:'Thunderstorm',
    96:'Thunderstorm with hail',
    99:'Thunderstorm with heavy hail'
  };
  const weatherIcons={
    0:'☀️',
    1:'🌤️',
    2:'⛅',
    3:'☁️',
    45:'🌫️',
    48:'🌫️',
    51:'🌦️',
    53:'🌦️',
    55:'🌧️',
    56:'🌧️',
    57:'🌧️',
    61:'🌧️',
    63:'🌧️',
    65:'🌧️',
    66:'🌧️',
    67:'🌧️',
    71:'❄️',
    73:'❄️',
    75:'❄️',
    77:'❄️',
    80:'🌦️',
    81:'🌧️',
    82:'🌧️',
    85:'🌨️',
    86:'🌨️',
    95:'⛈️',
    96:'⛈️',
    99:'⛈️'
  };

  function showStatus(message,state){
    weatherStatus.textContent=message;
    weatherStatus.dataset.state=state;
  }

  function requestLocation(){
    return new Promise((resolve,reject)=>{
      if(!navigator.geolocation){
        reject(new Error('Location access is not available in this browser.'));
        return;
      }
      navigator.geolocation.getCurrentPosition(resolve,error=>{
        const messages={
          1:'Location permission was denied. Allow location access in your browser and try again.',
          2:'Your location could not be determined. Check your device location settings and try again.',
          3:'The location request timed out. Please try again.'
        };
        reject(new Error(messages[error.code]||'Could not get your location. Please try again.'));
      },{enableHighAccuracy:false,maximumAge:900000,timeout:10000});
    });
  }

  function weatherUrl(latitude,longitude){
    const params=new URLSearchParams({
      latitude:latitude.toFixed(2),
      longitude:longitude.toFixed(2),
      current:'temperature_2m,relative_humidity_2m,apparent_temperature,weather_code',
      daily:'temperature_2m_max,temperature_2m_min',
      timezone:'auto',
      forecast_days:'1'
    });
    return `https://api.open-meteo.com/v1/forecast?${params}`;
  }

  function validNumber(value){
    return typeof value==='number'&&Number.isFinite(value);
  }

  function renderWeather(data){
    const current=data.current;
    const daily=data.daily;
    const low=daily.temperature_2m_min?.[0];
    const high=daily.temperature_2m_max?.[0];
    if(!current||!daily||!validNumber(current.temperature_2m)
      ||!validNumber(current.apparent_temperature)
      ||!validNumber(current.relative_humidity_2m)
      ||!validNumber(low)||!validNumber(high)){
      throw new Error('The weather service returned incomplete data. Please try again later.');
    }

    const code=Number(current.weather_code);
    if(weatherFields.icon){
      weatherFields.icon.textContent=weatherIcons[code]||'🌡️';
    }
    weatherFields.condition.textContent=weatherDescriptions[code]||'Weather conditions unavailable';
    weatherFields.temperature.textContent=`${Math.round(current.temperature_2m)}°C`;
    weatherFields.feelsLike.textContent=`Feels like ${Math.round(current.apparent_temperature)}°C`;
    weatherFields.humidity.textContent=`${Math.round(current.relative_humidity_2m)}%`;
    weatherFields.low.textContent=`${Math.round(low)}°C`;
    weatherFields.high.textContent=`${Math.round(high)}°C`;
    weatherFields.insight.textContent=current.apparent_temperature>=32
      ?'Hot conditions may increase cooling needs. Compare this context with your meter readings; weather does not measure electricity use.'
      :'Weather is context only. Compare it with your meter readings to see whether it coincides with changes in electricity use.';
    weatherResult.hidden=false;
  }

  weatherButton.addEventListener('click',async()=>{
    weatherButton.disabled=true;
    showStatus('Requesting your approximate location…','loading');
    weatherResult.hidden=true;
    try{
      const position=await requestLocation();
      showStatus('Loading local forecast…','loading');
      const response=await fetch(weatherUrl(position.coords.latitude,position.coords.longitude),{
        headers:{Accept:'application/json'}
      });
      if(!response.ok){
        throw new Error('The weather service is temporarily unavailable. Please try again later.');
      }
      const data=await response.json();
      renderWeather(data);
      showStatus('Weather near your approximate location. Forecast data may differ from local conditions.','success');
    }catch(error){
      showStatus(error instanceof Error?error.message:'Could not load the local forecast. Please try again.','error');
    }finally{
      weatherButton.disabled=false;
    }
  });
}
