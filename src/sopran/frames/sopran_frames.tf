KPL/FK

SOPRAN dynamic frames
===========================================================================

   SPICE frame definitions for the solar-ecliptic frames that SOPRAN
   products use and NAIF does not distribute. FrameContext loads this kernel
   automatically when a transform involves SSE or GSE.

   SOPRAN_ECLIPDATE
      Mean ecliptic and equinox of date (IAU 1976 precession, IAU 1980
      obliquity), the example definition of the NAIF Frames Required Reading.

   SSE (Selenocentric Solar Ecliptic)
      X points from the Moon to the Sun; Y is the ecliptic north pole (of
      date) crossed with X; Z = X x Y. Z is therefore close to, but not
      exactly, ecliptic north because the Moon leaves the ecliptic plane.
      This follows the THEMIS/ARTEMIS SPEDAS routines gse2sse.pro and
      sse2sel.pro (projects/themis/state/cotrans).

   GSE (Geocentric Solar Ecliptic)
      X points from the Earth to the Sun; Z is the ecliptic north pole (of
      date) made perpendicular to X; Y = Z x X.

   Positions in these frames are centred on the Moon (SSE) and the Earth
   (GSE); SOPRAN moves the origin of position vectors separately.

   Frame ID codes are taken from the range NAIF reserves for users
   (1400000-2000000).

\begindata

   FRAME_SOPRAN_ECLIPDATE         =  1490010
   FRAME_1490010_NAME             = 'SOPRAN_ECLIPDATE'
   FRAME_1490010_CLASS            =  5
   FRAME_1490010_CLASS_ID         =  1490010
   FRAME_1490010_CENTER           =  399
   FRAME_1490010_RELATIVE         = 'J2000'
   FRAME_1490010_DEF_STYLE        = 'PARAMETERIZED'
   FRAME_1490010_FAMILY           = 'MEAN_ECLIPTIC_AND_EQUINOX_OF_DATE'
   FRAME_1490010_PREC_MODEL       = 'EARTH_IAU_1976'
   FRAME_1490010_OBLIQ_MODEL      = 'EARTH_IAU_1980'
   FRAME_1490010_ROTATION_STATE   = 'ROTATING'

   FRAME_SSE                      =  1490001
   FRAME_1490001_NAME             = 'SSE'
   FRAME_1490001_CLASS            =  5
   FRAME_1490001_CLASS_ID         =  1490001
   FRAME_1490001_CENTER           =  301
   FRAME_1490001_RELATIVE         = 'J2000'
   FRAME_1490001_DEF_STYLE        = 'PARAMETERIZED'
   FRAME_1490001_FAMILY           = 'TWO-VECTOR'
   FRAME_1490001_PRI_AXIS         = 'X'
   FRAME_1490001_PRI_VECTOR_DEF   = 'OBSERVER_TARGET_POSITION'
   FRAME_1490001_PRI_OBSERVER     = 'MOON'
   FRAME_1490001_PRI_TARGET       = 'SUN'
   FRAME_1490001_PRI_ABCORR       = 'NONE'
   FRAME_1490001_SEC_AXIS         = 'Z'
   FRAME_1490001_SEC_VECTOR_DEF   = 'CONSTANT'
   FRAME_1490001_SEC_FRAME        = 'SOPRAN_ECLIPDATE'
   FRAME_1490001_SEC_SPEC         = 'RECTANGULAR'
   FRAME_1490001_SEC_VECTOR       = ( 0, 0, 1 )

   FRAME_GSE                      =  1490002
   FRAME_1490002_NAME             = 'GSE'
   FRAME_1490002_CLASS            =  5
   FRAME_1490002_CLASS_ID         =  1490002
   FRAME_1490002_CENTER           =  399
   FRAME_1490002_RELATIVE         = 'J2000'
   FRAME_1490002_DEF_STYLE        = 'PARAMETERIZED'
   FRAME_1490002_FAMILY           = 'TWO-VECTOR'
   FRAME_1490002_PRI_AXIS         = 'X'
   FRAME_1490002_PRI_VECTOR_DEF   = 'OBSERVER_TARGET_POSITION'
   FRAME_1490002_PRI_OBSERVER     = 'EARTH'
   FRAME_1490002_PRI_TARGET       = 'SUN'
   FRAME_1490002_PRI_ABCORR       = 'NONE'
   FRAME_1490002_SEC_AXIS         = 'Z'
   FRAME_1490002_SEC_VECTOR_DEF   = 'CONSTANT'
   FRAME_1490002_SEC_FRAME        = 'SOPRAN_ECLIPDATE'
   FRAME_1490002_SEC_SPEC         = 'RECTANGULAR'
   FRAME_1490002_SEC_VECTOR       = ( 0, 0, 1 )

\begintext
